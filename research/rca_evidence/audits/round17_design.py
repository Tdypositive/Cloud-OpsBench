"""Round 17 development validation of repaired ASRS runtime.

Select two code and two performance cases in original round-16 order,
only from assignments with zero attempted arms. No score or label reads.
This is a new four-arm development plan, not a resumed round-16 trial.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from native_main_experiment import ARMS,CONTRASTS,digest,verify_plan,envelope
from native_independent_evidence import RUBRIC,CONDITIONS,VERDICTS

PARENT_PLAN_ID="24d2a824836ecee2db402c23cef523ccf303226e52e3d64314531989636e0b47"
PARENT_RUN_ID=48536740691
SEED=20261210
COUNTS={"codedefect":2,"performance":2}
SETTINGS={"tools":200,"models":200,"diagnostic_tokens":4096,"review_tokens":16384}

def read(p):
    return json.loads(p.read_bytes())

def write(p,obj):
    with p.open("x",encoding="utf-8") as f:
        json.dump(obj,f,sort_keys=True,indent=2,ensure_ascii=False)

def select(assignments,attempts):
    ordered=[(a["case"],arm) for a in assignments for arm in a["arms"]]
    assert len(ordered)==48 and len(set(ordered))==48 and attempts==ordered[:13]
    touched={c for c,_ in attempts}
    selected=[]
    counts=Counter()
    eligible=[a["case"] for a in assignments if a["case"] not in touched]
    for case in eligible:
        category=case.split("/")[1]
        if counts[category]<COUNTS.get(category,0):
            selected.append(case)
            counts[category]+=1
    assert dict(counts)==COUNTS and len(selected)==4
    return selected,eligible

def cohort(runs,out):
    p=read(runs/"plan.json")
    assert p["plan_id"]==PARENT_PLAN_ID
    assert digest({k:v for k,v in p.items() if k!="plan_id"})==PARENT_PLAN_ID
    assert tuple(p["arms"])==ARMS and len(p["assignments"])==12
    assert all(set(a["arms"])==set(ARMS) for a in p["assignments"])
    events=[json.loads(l) for l in (runs/"execution_events.jsonl").read_text().splitlines() if l.strip()]
    starts=[(e["case"],e["arm"]) for e in events if e["event"]=="started"]
    completed=[(e["case"],e["arm"]) for e in events if e["event"]=="completed"]
    assert starts==completed and len(starts)==13
    selected,eligible=select(p["assignments"],starts)
    body={"schema":1,"purpose":"development_only_not_confirmatory_test","cases":selected,
          "note":"Round 17 reliability development: four cases selected without scores, untouched in round 16; not certified held-out.",
          "provenance":{"selection":"first_two_per_hard_category_among_zero_attempted_parent_cases",
            "parent_plan_id":PARENT_PLAN_ID,"parent_run_id":PARENT_RUN_ID,
            "parent_plan_sha256":sha256((runs/"plan.json").read_bytes()).hexdigest(),
            "execution_events_sha256":sha256((runs/"execution_events.jsonl").read_bytes()).hexdigest(),
            "parent_assignments":p["assignments"],"parent_started_pairs":[list(x) for x in starts],
            "eligible_cases":eligible,"sample_by_category":COUNTS,"certified_held_out":False}}
    write(out,body)
    print(json.dumps({"round17_cohort":{"selected":selected,"eligible":eligible,"parent_attempted":len(starts),"new_model_requests":0}},sort_keys=True))

def freeze(cohort_path,plan_path,out):
    c,p=read(cohort_path),read(plan_path)
    verify_plan(ROOT,p)
    v=c["provenance"]
    assert v["parent_plan_id"]==PARENT_PLAN_ID and v["parent_run_id"]==PARENT_RUN_ID
    chosen,eligible=select(v["parent_assignments"],[tuple(x) for x in v["parent_started_pairs"]])
    assert c["cases"]==chosen and v["eligible_cases"]==eligible and v["certified_held_out"] is False
    assert set(chosen)=={a["case"] for a in p["assignments"]} and len(p["assignments"])==4
    assert p["cohort_sha256"]==sha256(cohort_path.read_bytes()).hexdigest()
    assert p["settings"]==SETTINGS and p["seed"]==SEED and tuple(p["arms"])==ARMS
    assert p["model"]=="qwen3.8-flash" and p["temperature"]==0 and p["qwen"] is False
    assert p["shared_output_protocol"] is True and p["provider_timeout_seconds"]==180 and p["automatic_retries"]==0
    body={"schema":1,"purpose":"reliability_development_not_confirmatory","plan_id":p["plan_id"],
          "revision":p["code_revision"],"cohort_sha256":p["cohort_sha256"],"parent_plan_id":PARENT_PLAN_ID,
          "cohort_case_set_digest":digest(sorted(chosen)),"model":p["model"],"temperature":p["temperature"],
          "settings":SETTINGS,"provider_timeout_seconds":180,"thinking_parameter":"omitted","shared_output_protocol":True,
          "official_accuracy":["JRA","CA","FA"],"independent_evidence_conditions":list(CONDITIONS),
          "independent_rubric":RUBRIC,"independent_verdicts":sorted(VERDICTS),
          "paired_contrasts":[list(x) for x in CONTRASTS],
          "paired_bootstrap":{"seed":SEED,"resamples":10000,"interval":0.95,"scope":"descriptive_development_only"},
          "historical_results_unchanged":True,**envelope(p)}
    contract=dict(body,analysis_id=digest(body))
    write(out,contract)
    print(json.dumps({"round17_freeze":{"plan_id":p["plan_id"],"analysis_id":contract["analysis_id"],
           "revision":p["code_revision"],**envelope(p)}},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="mode",required=True)
    a=sub.add_parser("cohort")
    for k in ("runs","out"):
        a.add_argument("--"+k,type=Path,required=True)
    a=sub.add_parser("freeze")
    for k in ("cohort","plan","out"):
        a.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.mode=="cohort":
        cohort(a.runs,a.out)
    else:
        freeze(a.cohort,a.plan,a.out)
