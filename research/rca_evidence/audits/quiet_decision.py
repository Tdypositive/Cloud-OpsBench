"""Paired decision replay from real, pre-submit development histories. No model access."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import hashlib
import json
import sys

from prefix_horizon import REPO, stage, engine, read, tool_steps
from object_trajectory import journal, need
from cdea_quiet_placement import PlacementLedger, advance, MARKER
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
from branch_ledger import (SELECT, REPO as REPOSITORY, RESERVE, approval, batch_id, digest)
from blind_event_register import MODEL, LIMIT, stage as seal

COUNT=26
FROZEN="42269109eeb1c8b136a8c1b75d3cd7c138234412badb44fa2b6533ed81a70508"

def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def render(trace,n,reg):
    from harness.context import ContextBuilder
    from runtime.contracts import build_expected_output
    from runtime.skills import SymptomDagRegistry
    from tools.cloudops import render_tools_description
    skills=SymptomDagRegistry.load(REPO/"agents/cloudops_skill_agent/harness/skills/boutique",expected_system="boutique")
    ctx=ContextBuilder.from_system_prompt(render_tools_description(reg),skills,build_expected_output("boutique"))
    history=[NS(**s) for s in trace["steps"][:n-1]]
    selected=[s.action_input["symptom_id"] for s in history if s.action_type=="internal" and s.action_name=="SelectSymptom" and not s.error]
    state=NS(question=trace["question"],max_steps=trace["max_steps"],current_step=len(history),
             history=history,active_symptom_id=selected[-1] if selected else None)
    return ctx.build(state)


def extract(rec,rt,rules):
    from tools.cloudops import create_k8s_tools,build_tool_registry
    from runtime.core import ToolExecutor
    path,case,n,draft,source,binding=rec
    trace=read(path)
    ledger=PlacementLedger(trace["metadata"]["namespace"],rt.component,rules)
    reg=build_tool_registry(create_k8s_tools(str(REPO/'benchmark/boutique'/case[0]/case[1]),system='boutique',fault_category=case[0]))
    tools=ChargedNativeTools(ToolExecutor(reg),40)
    acq=NativeCDEA(ledger,tools,reg,rt.component,rules)
    notices=[]
    for s in tool_steps(rec):
        step=NS(**s)
        ledger.append(step)
        msg=advance(acq,[step],40)
        if msg:
            notices.append((step.step_id,msg))
    if not notices:
        return None
    calls=journal(path.with_name("model.jsonl"))
    plain=render(trace,n,reg)
    need(len(notices)==1 and tools.calls==2 and binding=="exact_receipt","Unbound evidence")
    start,msg=notices[0]
    need(0<start<n and all(s["action_type"]=="internal" and not s["error"]
                            for s in trace["steps"][start:n-1]),"Different evidence at decision")
    prior_differences=[]
    for j,s in enumerate(trace["steps"][:n],1):
        call=calls[j-1]
        need(s["step_id"]==j and s["raw_model_output"]==call["text"] and call["model"]==MODEL
             and call["status"]=="received" and call["response_id"],"Journal drift")
        need(s["prompt_sha256"]==call["prompt_sha256"],"Journal hash drift")
        if sha(render(trace,j,reg))!=call["prompt_sha256"]:
            prior_differences.append(j)
    need(sha(plain)==calls[n-1]["prompt_sha256"] and n not in prior_differences,"Decision mismatch")
    need(MARKER not in plain and msg.startswith(MARKER) and msg.count(MARKER)==1,"Evidence contamination")
    from runtime.core import OutputParser
    from runtime.skills import SymptomDagRegistry
    parsed=OutputParser().parse(calls[n-1]["text"])
    need(parsed.get("action_name")=="Submit" and not OutputParser.validate_submit_payload(parsed["action_input"])
         and parsed["action_input"]["top_3_predictions"]==draft,"Draft binding")
    return dict(case=case,plain=plain,msg=msg,n=n,start=start,history=draft[0],prior_differences=prior_differences,
                steps=[s["action_name"] for s in trace["steps"][:n-1]],
                tools=tuple(sorted(reg)),symptoms=tuple(sorted(
                  SymptomDagRegistry.load(
                    REPO/"agents/cloudops_skill_agent/harness/skills/boutique",expected_system="boutique").dags)))


def schedule(rows):
    panel=sorted(rows,key=lambda r:sha("decision-76-v1\n"+r["plain"]))
    bank=[]
    payloads=[]
    for i,r in enumerate(panel):
        for arm in (("plain","evidence") if i%2==0 else ("evidence","plain")):
            content=r["plain"]+(r["msg"] if arm=="evidence" else "")
            bank.append((sha(content),content))
            payloads.append(dict(model=MODEL,messages=[dict(role="user",content=content)],
                                 temperature=0,max_tokens=4096))
    need(len(set(k for k,_ in bank))==len(bank),"Repeated decision prompt")
    return panel,bank,payloads


def fingerprint(payloads):
    return digest(dict(schema=1,domain="fixed",payload_sha256=[digest(p) for p in payloads]))


def inputs(_=None):
    with TemporaryDirectory() as d,redirect_stdout(StringIO()):
        _,records=stage(Path(d))
        need(len(records)==139 and len({r[1] for r in records})==96,"Development pool changed")
        with engine(REPO) as rt:
            rules=rt.component.load_rules()
            rows=[v for r in records if (v:=extract(r,rt,rules))]
    need(len(rows)==13 and len({r["case"] for r in rows})==8,"Placement cohort changed")
    panel,bank,payloads=schedule(rows)
    need(fingerprint(payloads)==FROZEN,"Input freeze mismatch")
    return panel,bank,payloads


def documents(payloads,revision,encrypted_digest):
    study=fingerprint(payloads)
    slots=[digest(p) for p in payloads]
    need(study==FROZEN and len(slots)==len(set(slots))==COUNT,"Unexpected study")
    authority=dict(owner=SELECT,authority="specific-owner-grant",study=study,
        calls=COUNT,batch_cap=LIMIT,source_commit=revision,model=MODEL,
        scope="2026-12-26 phase 76 owner grant. Original and evidence-only next decisions "
              "for 13 matched histories. At most 26 serial calls and 3000000 ledger tokens "
              "including in-flight reservations. No retries or follow-on tool execution.")
    grant=digest(authority)
    auth_id=digest(["owner-grant",grant])
    pid=batch_id(SELECT,auth_id,study)
    plan=dict(kind="fixed",plan_id=pid,study_id=study,phase=76,order="sha256-decision-76-v1-alternating",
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
    seal(inputs,documents,76)
