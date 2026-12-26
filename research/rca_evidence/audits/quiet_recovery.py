"""Rebuild all paths to step five. Only unfinished paths can request step six."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import json
import os

import quiet_decision as first
import quiet_continuation as second
from quiet_decision import REPO, MARKER, MODEL, engine, fingerprint, read, sha, stage
from shared_output_protocol import REMINDER, add_reminder
from branch_ledger import need, SELECT, REPO as REPOSITORY, RESERVE, approval, batch_id, digest
from blind_event_register import LIMIT, stage as seal

COUNT = 12
FROZEN = "04bbedaf954ff8d6848768f015bda1e85b5824652089e70de85f5d439bbbdfc7"

RUN77 = "51935862304"
PLAN77 = "b3c88b4453cf4a595ea6109abd65f056e41d2c65bcb7525688ab1d63e44e3b38"


def transition(row, branch, responses):
    trace = row["trace"]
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
    selected = [s.action_input["symptom_id"] for s in state.history
                if s.action_name == "SelectSymptom" and not s.error]
    state.symptom_selection_history = selected
    state.active_symptom_id = selected[-1] if selected else None
    need(ctx.build(state) == row["plain"], "Initial request drift")
    parser = OutputParser()
    actions = []
    for j, reply in enumerate(responses):
        notice = row["msg"] if branch != "a" and (j == 0 or branch == "keep") else ""
        prompt = ctx.build(state) + notice
        need(sha(prompt) == reply["prompt_sha256"] and REMINDER not in prompt
             and "Action: Submit\nAction Input:" in prompt, "Source prompt drift")
        harness = CloudOpsHarness(NS(build=lambda _: prompt), NS(generate=lambda _:reply),
                                  parser, None, None, skills)
        step = harness._run_agent_step(state)
        need(step.raw_model_output == reply["text"] and step.step_id == n+j, "Action drift")
        state.history.append(step)
        state.current_step += 1
        if step.action_type == "submit" and not step.error:
            need(j == len(responses)-1, "Continued after Submit")
            return actions + ["submit"], None
        if step.action_type == "internal" and step.action_name == "SelectSymptom" and not step.error:
            actions.append("symptom")
        else:
            need(step.action_type == "invalid" and step.error, "Unplanned action")
            actions.append("invalid")
    need(state.current_step == 5 and state.max_steps > 5 and state.active_symptom_id,
         "Unexpected native boundary")
    plain = ctx.build(state)
    need(MARKER not in plain and REMINDER not in plain and
         "Active symptom: "+state.active_symptom_id in plain and ctx._format_step(step) in plain,
         "Unexpected sixth prompt")
    if actions[-1] == "invalid":
        body = json.loads(step.raw_model_output)
        need(isinstance(body,dict) and not parser.validate_submit_payload(body)
             and step.error.startswith("Expected exactly one Action") and step.error in plain
             and not step.thought and not step.action_input and step.raw_model_output not in plain
             and ctx._format_step(step) == "Step 5\nError: "+step.error, "Unexpected invalid history")
        actions[-1] = "bare"
    return actions, plain


def schedule(paths):
    rows = sorted((r for r in paths if r["plain"] is not None),
                  key=lambda r:sha("recovery-78-v1\n"+r["plain"]))
    bank = {}
    payloads = []
    for i, row in enumerate(rows):
        plain = row["plain"]
        reminded = add_reminder(plain, True)
        need(REMINDER not in plain and reminded == plain+REMINDER, "Reminder not isolated")
        for prompt in ((plain,reminded) if i%2 == 0 else (reminded,plain)):
            key = sha(prompt)
            if key in bank:
                need(bank[key] == prompt, "Prompt mismatch")
                continue
            bank[key] = prompt
            payloads.append(dict(model=MODEL,messages=[dict(role="user",content=prompt)],
                                 temperature=0,max_tokens=4096))
    return list(bank.items()),payloads


def join(panel, replies76, follow, replies77):
    by76 = {r["prompt_sha256"]:r for r in replies76}
    by77 = {r["prompt_sha256"]:r for r in replies77}
    need(len(by76)==26 and len(by77)==13, "Incomplete sources")
    nexts = {x["pair"]:x["prompts"] for x in follow}
    paths = []
    for i,row in enumerate(panel,1):
        prompts = nexts.get(i,{})
        for branch in (("a","b","keep") if "keep" in prompts else ("a","b")):
            original = row["plain"] + ("" if branch == "a" else row["msg"])
            responses = [by76[sha(original)]]
            if branch in prompts:
                responses.append(by77.pop(sha(prompts[branch])))
            actions, plain = transition(row,branch,responses)
            paths.append(dict(pair=i,branch=branch,row=row,actions=actions,plain=plain,last=responses[-1]))
    need(not by77 and len(paths)==30 and Counter(x["actions"][-1] for x in paths)==
         Counter(submit=24,bare=5,symptom=1), "Unexpected terminal split")
    return paths


def inputs(archive):
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _,records = stage(Path(d))
        need(len(records)==139 and len({r[1] for r in records})==96, "Pool drift")
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            panel,bank,payloads = first.schedule([dict(v,trace=read(r[0])) for r in records
                                                 if (v:=first.extract(r,rt,rules))])
            need(fingerprint(payloads)==first.FROZEN, "Source 76 drift")
            replies76,_ = second.recover(archive,second.RUN76,second.PLAN76,76,bank,payloads)
            follow,bank,payloads = second.follow(panel,replies76)
            need(fingerprint(payloads)==second.FROZEN, "Source 77 drift")
            replies77,_ = second.recover(archive.with_name("event77.tar.gz"),RUN77,PLAN77,77,bank,payloads)
            paths = join(panel,replies76,follow,replies77)
    bank,payloads = schedule(paths)
    for x in paths:
        if x["plain"] is not None:
            print("PATH78",x["pair"],x["branch"],x["actions"][-1],
                  [j for j,(_,p) in enumerate(bank,1) if p in (x["plain"],x["plain"]+REMINDER)])
    print("PREVIEW78",len(bank),fingerprint(payloads))
    need(len(payloads)==COUNT and fingerprint(payloads)==FROZEN, "Recovery freeze mismatch")
    return paths,bank,payloads


def documents(payloads,revision,encrypted_digest):
    study=fingerprint(payloads)
    slots=[digest(p) for p in payloads]
    need(study==FROZEN and len(slots)==len(set(slots))==COUNT,"Unexpected study")
    authority=dict(owner=SELECT,authority="specific-owner-grant",study=study,
        calls=COUNT,batch_cap=LIMIT,source_commit=revision,model=MODEL,
        scope="2026-12-26 phase 78 specific owner grant. Six unsubmitted step-six histories "
              "each with native input and with the existing shared format reminder only. "
              "At most 12 serial calls and 3000000 ledger tokens including in-flight reservations. "
              "No retries or new external tool execution.")
    grant=digest(authority)
    auth_id=digest(["owner-grant",grant])
    pid=batch_id(SELECT,auth_id,study)
    plan=dict(kind="fixed",plan_id=pid,study_id=study,phase=78,order="recovery-78-v1-alternating",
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
    seal(inputs,documents,78)
