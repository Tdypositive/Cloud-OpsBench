"""Offline only. Exercise both native arms with matched saved answers and in-memory receipts.
Use the runtime, audits and accounting directories on PYTHONPATH from the repo root.
"""
from pathlib import Path
import os
from tempfile import TemporaryDirectory

from node_event_preflight import Fixture, Memory, read
from branch_execution import execute_guarded, native_spec
from branch_ledger import SELECT, REPO, RESERVE, batch_id, paths, digest, fold, approval
import native_main_experiment as n
import overnight_budget as budget
from cdea_quiet_placement import MARKER


def main(root):
    from prefix_horizon import stage
    _,records=stage(root/"history")
    cases=["boutique/scheduling/"+str(x) for x in (9,16,105,83)]
    saved={}
    for rec in records:
        saved.setdefault("boutique/"+"/".join(rec[1]),[s["raw_model_output"] for s in read(rec[0])["steps"][:rec[2]]])
    study=n.make_plan(n.ROOT,cases,cohort_digest=digest(dict(schema=1,purpose="development_only_not_confirmatory_test",cases=cases)),
        model=budget.MODEL, temperature=0, qwen=False, settings=dict(models=40,tools=40,diagnostic_tokens=4096,review_tokens=16384),
        seed=20261226,provider_timeout_seconds=300,quiet_placement=True,
        selected_arms=["native_baseline","native_cdea"])
    _, seq, slots=native_spec(n,n.ROOT,study)
    auth=digest(["fixture-only",study["plan_id"]])
    pid=batch_id(SELECT,auth,study["plan_id"])
    plan=dict(plan_id=pid,kind="native",study=study)
    src=study["code_revision"]
    a=dict(owner=SELECT,repo=REPO,plan=pid,source_commit=src,auth_id=auth,calls=len(slots),
           batch_cap=5000000,reserve=RESERVE,slots=slots,kind="native",model=budget.MODEL,
           timeout=300,study_id=study["plan_id"],plan_document_sha256=digest(plan))
    store=Memory(a)
    prev=fold(store.doc,read(store.home/"opening.json"),SELECT,store.doc["opening"])
    sdk=Fixture([x for case,arm in seq for x in saved[case]])
    env=dict(GITHUB_REF="refs/heads/"+SELECT,GITHUB_REPOSITORY=REPO,GITHUB_RUN_ATTEMPT="1",
             GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID="000001")
    output=root/"simulation"
    try:
        result=execute_guarded(store=store,env=env,at=src,approved_digest=approval(a,SELECT,pid),
                    code=n.ROOT,revision=src,plan=plan,output=output,budget=budget,sdk=sdk,native=n,dependency_path=os.environ["PYTHONPATH"])
    except Exception:
        for p in sorted(output.glob("worker-*.txt")):
            for line in p.read_text().splitlines()[-12:]:
                if "Error" in line or 'File "' in line:
                    print(line[:220])
        raise
    delivered=0
    matched=0
    for case,arm in seq:
        folder=n.arm_path(output,case,arm)
        steps=read(folder/"trace.json")["steps"]
        changed=any(MARKER in s["prompt"] for s in steps)
        assert not changed or arm=="native_cdea"
        print(case,arm,len(steps),changed,flush=True)
        if arm=="native_cdea":
            print([(a.get("status"),a.get("source_step")) for a in read(folder/"advice.json")])
            baseline=read(n.arm_path(output,case,"native_baseline")/"trace.json")["steps"]
            for st,orig in zip(steps,baseline,strict=True):
                if MARKER not in st["prompt"]:
                    matched+=1
                    assert st["prompt"]==orig["prompt"],(case,st["step_id"])
        delivered+=changed
    state=fold(store.doc,read(store.home/"opening.json"),SELECT,store.doc["opening"])
    assert state["open_new"]==prev["open_new"] and result["requests"]==sdk.calls and delivered==2 and matched==16
    print("FROZEN mock",len(seq),sdk.calls,"deliveries",delivered,"identical prompts",matched,"live_calls",0)
if __name__=="__main__":
    with TemporaryDirectory() as tmp:
        main(Path(tmp))
