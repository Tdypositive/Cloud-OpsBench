"""Single native transition from sealed decisions. No external tools or model client."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import json
import os
import re
import tarfile

import quiet_decision as prior
from quiet_decision import REPO, MODEL, MARKER, sha, fingerprint, engine, stage, read
from blind_event_score import reconcile
from branch_ledger import SELECT, digest, fold, need, paths

COUNT=13
FROZEN="c10af29192823d3076a8800432e78425ad66b0197a3e22152747e8e563028931"

from branch_ledger import REPO as REPOSITORY, RESERVE, approval, batch_id
from blind_event_register import LIMIT, stage as seal

RUN76="51926015820"
PLAN76="b05e4b6edcb092ef8e33020e577d869fb7bef97b62668ddb26c3b6610d65603a"


def recover(file, run, pid, phase, bank, payloads):
    home=Path(paths(SELECT))
    def load(key):
        return json.loads((home/(key+".json")).read_bytes())
    doc,cut,act=map(load,("journal","opening","activation"))
    fold(doc,cut,SELECT,act["opening_sha256"])
    a=load("approvals/"+pid)
    plan=load("plans/"+pid)
    need(plan["phase"]==phase and a["study_id"]==plan["study_id"]==fingerprint(payloads) and
         a["plan_document_sha256"]==digest(plan) and act["authorized_plans"][pid]["approval_sha256"]==digest(a),
         "Unexpected registration")
    with tarfile.open(file,"r:gz") as ar:
        files=[m for m in ar.getmembers() if m.name=="v2-run/replies.jsonl"]
        need(len(files)==1 and files[0].isfile() and files[0].size<100_000_000,"Reply stream unavailable")
        raw=[json.loads(l) for l in ar.extractfile(files[0])]
    return reconcile(doc,a,run,bank,payloads,raw,expected=len(payloads))


def replay(row, trace, reply, notice):
    from harness.context import ContextBuilder
    from harness.harness import CloudOpsHarness
    from runtime.core import CaseState, OutputParser
    from runtime.contracts import build_expected_output
    from runtime.skills import SymptomDagRegistry
    from tools.cloudops import create_k8s_tools,build_tool_registry,render_tools_description

    case=row["case"]
    reg=build_tool_registry(create_k8s_tools(str(REPO/'benchmark/boutique'/case[0]/case[1]),
                                            system='boutique',fault_category=case[0]))
    skills=SymptomDagRegistry.load(REPO/"agents/cloudops_skill_agent/harness/skills/boutique",expected_system="boutique")
    ctx=ContextBuilder.from_system_prompt(render_tools_description(reg),skills,build_expected_output("boutique"))
    n=row["n"]
    state=CaseState(case_id=case[1],system_name="boutique",question=trace["question"],
                    max_steps=trace["max_steps"],current_step=n-1,metadata=trace["metadata"],
                    history=[NS(**s) for s in trace["steps"][:n-1]])
    need(all(s.action_type=="tool" and not s.error for s in state.history) and
         ctx.build(state)==row["plain"] and n<state.max_steps,"Native prefix drift")
    builder=NS(build=lambda st:ctx.build(st)+notice)
    runner=NS(generate=lambda prompt:dict(text=reply["text"]))
    step=CloudOpsHarness(builder,runner,OutputParser(),None,None,skills)._run_agent_step(state)
    need(step.raw_model_output==reply["text"] and sha(step.prompt)==reply["prompt_sha256"],
         "Unmatched source response")
    state.history.append(step)
    state.current_step+=1
    if step.action_type=="submit" and not step.error:
        return None,dict(action="submit")
    selected=step.action_type=="internal" and step.action_name=="SelectSymptom" and not step.error
    need((selected and state.active_symptom_id) or (step.action_type=="invalid" and step.error),
         "Unexpected transition")
    plain=ctx.build(state)
    need(MARKER not in plain and ctx._format_step(step) in plain and
         (not selected or f"Active symptom: {state.active_symptom_id}" in plain),"History drift")
    return plain,dict(action="symptom" if selected else "invalid",
                      graph=bool(state.active_symptom_id),packet=row["msg"] in plain,
                      event_before=event(row["plain"]),event_in_step=event(ctx._format_step(step)),
                      event_after=event(plain),error_visible=bool(step.error and step.error in plain))


def event(text):
    return bool(re.search(r"\bNodeNotSchedulable\b",text,re.I))


def schedule(rows):
    bank={}
    payloads=[]
    for j,item in enumerate(rows):
        order=("a","b","keep") if j%2==0 else ("keep","b","a")
        for key in order:
            content=item["prompts"].get(key)
            if content is None:
                continue
            k=sha(content)
            if k in bank:
                need(bank[k]==content,"Content mismatch")
                continue
            bank[k]=content
            payloads.append(dict(model=MODEL,messages=[dict(role="user",content=content)],
                                 temperature=0,max_tokens=4096))
    return list(bank.items()),payloads


def follow(panel, replies):
    mapped={r["prompt_sha256"]:r for r in replies}
    need(len(mapped)==prior.COUNT,"Incomplete source")
    rows=[]
    for i,row in enumerate(panel,1):
        if "SelectSymptom" in row["steps"]:
            continue
        prompts,info,source={},{},{}
        for key,notice in (("a",""),("b",row["msg"])):
            source[key]=mapped[sha(row["plain"]+notice)]
            plain,info[key]=replay(row,row["trace"],source[key],notice)
            if plain is not None:
                prompts[key]=plain
                if notice and info[key]["action"]=="symptom":
                    prompts["keep"]=plain+notice
        rows.append(dict(pair=i,row=row,info=info,prompts=prompts,source=source))
    need(len({x["row"]["case"] for x in rows})==len(rows)==5 and
         all(x["row"]["n"]==4 for x in rows) and
         [sum(k in x["prompts"] for x in rows) for k in ("a","b","keep")]==[4,5,4],
         "Unexpected eligibility")
    bank,payloads=schedule(rows)
    return rows,bank,payloads


def inputs(archive):
    with TemporaryDirectory() as d,redirect_stdout(StringIO()):
        _,records=stage(Path(d))
        need(len(records)==139 and len({r[1] for r in records})==96,"Pool changed")
        with engine(REPO) as rt:
            rules=rt.component.load_rules()
            panel,bank,payloads=prior.schedule([dict(v,trace=read(r[0])) for r in records
                                                if (v:=prior.extract(r,rt,rules))])
            need(fingerprint(payloads)==prior.FROZEN,"Prior payloads changed")
            replies,_=recover(archive,RUN76,PLAN76,76,bank,payloads)
            result=follow(panel,replies)
    rows,bank,payloads=result
    for x in rows:
        print("STEP77",x["pair"],json.dumps(x["info"],sort_keys=True,separators=(",",":")))
    print("PREVIEW77",len(bank),fingerprint(payloads))
    need(len(payloads)==COUNT and fingerprint(payloads)==FROZEN,"Continuation drift")
    return result


def documents(payloads,revision,encrypted_digest):
    study=fingerprint(payloads)
    slots=[digest(p) for p in payloads]
    need(study==FROZEN and len(slots)==len(set(slots))==COUNT,"Unexpected study")
    authority=dict(owner=SELECT,authority="specific-owner-grant",study=study,
        calls=COUNT,batch_cap=LIMIT,source_commit=revision,model=MODEL,
        scope="2026-12-26 phase 77 owner grant. One native next decision for nine unfinished paths "
              "and four matched decisions retaining the same packet after symptom selection. "
              "At most 13 serial calls and 3000000 ledger tokens including in-flight reservations. "
              "No retries and no new external tool execution.")
    grant=digest(authority)
    auth_id=digest(["owner-grant",grant])
    pid=batch_id(SELECT,auth_id,study)
    plan=dict(kind="fixed",plan_id=pid,study_id=study,phase=77,order="source-76-pair-alternating-a-b-keep",
              serial=True,retries=0,timeout_seconds=300,temperature=0,max_tokens=4096)
    a=dict(owner=SELECT,repo=REPOSITORY,plan=pid,source_commit=revision,auth_id=auth_id,
           calls=COUNT,batch_cap=LIMIT,reserve=RESERVE,kind="fixed",model=MODEL,
           timeout=300,study_id=study,plan_document_sha256=digest(plan),slots=slots,
           encrypted_input_sha256=encrypted_digest,output_handling="encrypted-new-run-only")
    reg=dict(approval_sha256=approval(a,SELECT,pid),auth_id=auth_id,
             authority=authority["authority"],reviewed_authority_ref=grant,
             calls=COUNT,batch_cap=LIMIT,source_commit=revision)
    return authority,plan,a,reg


if __name__=="__main__":
    seal(inputs,documents,77)
