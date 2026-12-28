"""Phase 79 development-only cohort, paired native dry run and scoped registration."""
from collections import defaultdict
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from node_event_preflight import Fixture, Memory, read
from branch_execution import execute_guarded, native_spec
from branch_ledger import (SELECT, REPO, RESERVE, batch_id, paths, digest, fold, approval,
                           canonical, need)
from prefix_horizon import stage, engine, tool_steps
import native_main_experiment as n
import overnight_budget as budget
from cdea_quiet_placement import MARKER, PlacementLedger, advance, render
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
from shared_output_protocol import REMINDER

CASES = ["scheduling/10","scheduling/15","scheduling/145","admission/19"]
EXCLUDED = {"scheduling/"+str(i) for i in (9,16,105,83)}
CAP = 5_000_000


def select(buckets):
    def rank(c):
        return sha256(("quiet-79-v1/"+c).encode()).hexdigest()
    def take(level, prefix, count):
        eligible = [c for c,v in buckets.items()
                    if c.startswith(prefix+"/") and c not in EXCLUDED and max(v)==level]
        return sorted(eligible,key=rank)[:count]
    return take(2,"scheduling",2)+take(1,"scheduling",1)+take(0,"admission",1)


def cohort(root):
    _, records = stage(root/"history")
    need(len(records)==139 and len({r[1] for r in records})==96, "Archive changed")
    saved, buckets = {}, defaultdict(list)
    with engine(n.ROOT) as rt:
        from tools.cloudops import create_k8s_tools, build_tool_registry
        from runtime.core import ToolExecutor
        rules=rt.component.load_rules()
        for rec in records:
            case="/".join(rec[1])
            if rec[1][0] not in ("scheduling","admission"):
                continue
            trace = read(rec[0])
            reg=build_tool_registry(create_k8s_tools(str(n.ROOT/"benchmark/boutique"/case),
                                    system="boutique",fault_category=rec[1][0]))
            ledger=PlacementLedger(trace["metadata"]["namespace"],rt.component,rules)
            tools=ChargedNativeTools(ToolExecutor(reg),40)
            acq=NativeCDEA(ledger,tools,reg,rt.component,rules)
            shown=False
            for entry in tool_steps(rec):
                step=SimpleNamespace(**entry)
                ledger.append(step)
                if advance(acq,[step],40):
                    shown=True
            buckets[case].append(2 if shown else int(tools.calls>0))
            saved.setdefault((case,buckets[case][-1]),[s["raw_model_output"] for s in trace["steps"][:rec[2]]])
    selected=select(buckets)
    need(selected==CASES,"Not the authorized panel")
    return {"boutique/"+c:saved[c,max(buckets[c])] for c in selected}


def prepare(root):
    with redirect_stdout(StringIO()):
        saved=cohort(root)
    cases=list(saved)
    study=n.make_plan(n.ROOT,cases,cohort_digest=digest(dict(schema=1,purpose="development_only_not_confirmatory_test",cases=cases)),
        model=budget.MODEL,temperature=0,qwen=False,settings=dict(models=40,tools=40,diagnostic_tokens=4096,review_tokens=16384),
        seed=20261227,provider_timeout_seconds=300,shared_output_protocol=True,quiet_placement=True,
        selected_arms=["native_baseline","native_cdea"])
    ceiling, seq, slots=native_spec(n,n.ROOT,study)
    need(ceiling==40 and len(seq)==8 and len(slots)==320 and study["shared_output_protocol"]
         and not study.get("retain_after_symptom"),"Wrong plan")
    print("PANEL79",study["plan_id"],json.dumps(seq))
    src=study["code_revision"]
    need(src==os.environ["GITHUB_SHA"] and os.environ["GITHUB_REF"]=="refs/heads/"+SELECT
         and os.environ["GITHUB_RUN_ATTEMPT"]=="1","Not a first registration")
    authority=dict(authority="specific-owner-grant",owner=SELECT,study=study["plan_id"],
        model=budget.MODEL,diagnoses=8,calls_per_diagnosis=40,batch_cap=CAP,source_commit=src,
        scope="2026-12-26 phase 79 owner grant. Paired scheduling/10,15,145 and admission/19. "
              "Baseline and quiet placement CDEA with shared format reminder throughout. No ASRS, "
              "no retries or substitutions. At most 320 requests incl. 40 per diagnosis and 40 snapshot "
              "tool calls per diagnosis. 5M ledger tokens including reservations. Preflight required.")
    grant=digest(authority)
    auth=digest(["owner-grant",grant])
    pid=batch_id(SELECT,auth,study["plan_id"])
    plan=dict(plan_id=pid,kind="native",phase=79,study=study)
    a=dict(owner=SELECT,repo=REPO,plan=pid,source_commit=src,auth_id=auth,calls=len(slots),
           batch_cap=CAP,reserve=RESERVE,slots=slots,kind="native",model=budget.MODEL,
           timeout=300,study_id=study["plan_id"],plan_document_sha256=digest(plan),
           output_handling="encrypted-new-run-only")
    store=Memory(a)
    prev=fold(store.doc,read(store.home/"opening.json"),SELECT,store.doc["opening"])
    sdk=Fixture([x for case,arm in seq for x in saved[case]])
    env=dict(GITHUB_REF="refs/heads/"+SELECT,GITHUB_REPOSITORY=REPO,GITHUB_RUN_ATTEMPT="1",
             GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID="000001")
    output=root/"simulation"
    try:
        result=execute_guarded(store=store,env=env,at=src,approved_digest=approval(a,SELECT,pid),
            code=n.ROOT,revision=src,plan=plan,output=output,budget=budget,sdk=sdk,native=n,
            dependency_path=os.environ["PYTHONPATH"])
    except Exception:
        for p in sorted(output.glob("worker-*.txt")):
            for line in p.read_text().splitlines()[-10:]:
                if "Error" in line or 'File "' in line:
                    print(line[:160])
        raise
    for case in cases:
        base,treated=[n.arm_path(output,case,arm) for arm in study["arms"]]
        adv=read(treated/"advice.json")
        packets={r["source_step"]+1:render(r["packet"]) for r in adv if r.get("packet")}
        left,right=[read(p/"trace.json")["steps"] for p in (base,treated)]
        for x,y in zip(left,right,strict=True):
            msg=packets.get(y["step_id"],"")
            need(x["prompt"].endswith(REMINDER) and MARKER not in x["prompt"] and
                 y["prompt"]==x["prompt"][:-len(REMINDER)]+msg+REMINDER,"Different treatment")
        delta=read(treated/"result.json")["tools"]-read(base/"result.json")["tools"]
        print("SIM79",case,len(left),delta,sorted(packets))
        need(delta==(0 if case.endswith("admission/19") else 2) and
             len(packets)==int(case in cases[:2]),"Unexpected simulated acquisition")
    state=fold(store.doc,read(store.home/"opening.json"),SELECT,store.doc["opening"])
    need(state["open_new"]==prev["open_new"] and result["requests"]==sdk.calls==sum(map(len,saved.values()))*2,
         "Unmatched simulation")
    home=store.home
    act=read(home/"activation.json")
    journal=read(home/"journal.json")
    need(act["legacy_writer_retired"] and pid not in act["authorized_plans"]
         and not any(e["kind"]=="claim" and e["approval"]["study_id"]==study["plan_id"]
                     for e in journal["events"]), "Already registered")
    act["authorized_plans"][pid]=dict(approval_sha256=approval(a,SELECT,pid),auth_id=auth,
             authority=authority["authority"],reviewed_authority_ref=grant,
             calls=len(slots),batch_cap=CAP,source_commit=src)
    for part,key,obj in (("plans",pid,plan),("approvals",pid,a),("authority",grant,authority)):
        with (home/part/(key+".json")).open("xb") as f:
            f.write(canonical(obj))
    (home/"activation.json").write_bytes(canonical(act))
    print("REGISTER79",pid,digest(a),len(slots),CAP)


if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        prepare(Path(tmp))
