"""Offline contract for a CDEA-only paired development comparison.

Reuse the complete preceding independent development cohort, not outcome-selected cases.
Freeze three arms across two immutable revisions. The native four-arm plans
are compatibility envelopes only: this contract selects exactly twelve
workers. This module cannot invoke any provider or execute a worker.
"""
import argparse
import hashlib
import json
import random
from pathlib import Path

OLD="3d2155a515c5f90fbff79e0860982742932ed647"
NEW="a5704a6111d1961ab4e00038ad46549a2c94eabf"
PARENT_PLAN="f146f16d2243299fdbb0e20825e5db7ebdc1ff6d0e6a00f5c7066e80257cf434"
PARENT_RUN=48826729232
SEED=20261213
ARMS={
    "baseline":{"revision":NEW,"native_arm":"native_baseline","plan":"new-plan.json"},
    "previous_cdea":{"revision":OLD,"native_arm":"native_cdea","plan":"old-plan.json"},
    "question_cdea":{"revision":NEW,"native_arm":"native_cdea","plan":"new-plan.json"},
}
SETTINGS={"tools":200,"models":200,"diagnostic_tokens":4096,"review_tokens":16384}

def read(p):
    return json.loads(p.read_bytes())

def digest(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def write(p,obj):
    with p.open("x",encoding="utf-8") as f:
        json.dump(obj,f,sort_keys=True,indent=2,ensure_ascii=False)

def validate_settings(plan,revision):
    assert plan["code_revision"]==revision
    assert plan["model"]=="qwen3.8-flash" and plan["temperature"]==0
    assert plan["qwen"] is False and plan["shared_output_protocol"] is True
    assert plan["provider_timeout_seconds"]==300 and plan["automatic_retries"]==0
    assert plan["settings"]==SETTINGS
    assert plan["arm_flags"]["native_baseline"]=={"cdea":False,"asrs":False}
    assert plan["arm_flags"]["native_cdea"]=={"cdea":True,"asrs":False}
    assert len(plan["assignments"])==4
    cases=[a["case"] for a in plan["assignments"]]
    assert len(set(cases))==4
    return cases

def cohort(old_path,out):
    old=read(old_path)
    assert old["plan_id"]==PARENT_PLAN
    cases=validate_settings(old,OLD)
    write(out,{"schema":1,"purpose":"development_only_not_confirmatory_test",
        "cases":cases,"provenance":{"parent_run_id":PARENT_RUN,"parent_plan_id":PARENT_PLAN,
        "selection":"entire_parent_cohort_without_outcome_exclusion","certified_held_out":False}})

def freeze(old_path,new_path,cohort_path,out):
    old,new,c=read(old_path),read(new_path),read(cohort_path)
    assert old["plan_id"]==PARENT_PLAN
    cases=validate_settings(old,OLD)
    assert sorted(cases)==sorted(validate_settings(new,NEW))==sorted(c["cases"])
    assert c["provenance"]["selection"]=="entire_parent_cohort_without_outcome_exclusion"
    assert c["provenance"]["certified_held_out"] is False
    assert {a["case"]:a["files"] for a in old["assignments"]}=={a["case"]:a["files"] for a in new["assignments"]}
    assert old["native_source_fingerprint"]==new["native_source_fingerprint"]
    assert old["protocol_sha256"]==new["protocol_sha256"]
    assert new["cohort_sha256"]==hashlib.sha256(cohort_path.read_bytes()).hexdigest()
    rng=random.Random(SEED)
    cases=sorted(cases)
    rng.shuffle(cases)
    assignments=[]
    for case in cases:
        arms=sorted(ARMS)
        rng.shuffle(arms)
        assignments.extend({"case":case,"arm":a,**ARMS[a]} for a in arms)
    body={"schema":1,"purpose":"cdea_observability_entry_priority_context_paired_development_not_confirmatory",
        "parent_run_id":PARENT_RUN,"parent_plan_id":PARENT_PLAN,
        "seed":SEED,"cohort_sha256":hashlib.sha256(cohort_path.read_bytes()).hexdigest(),
        "native_plan_ids":{"old-plan.json":old["plan_id"],"new-plan.json":new["plan_id"]},
        "arms":ARMS,"assignments":assignments,"planned_runs":len(assignments),
        "model":"qwen3.8-flash","temperature":0,"thinking_parameter":"omitted",
        "provider_timeout_seconds":300,"automatic_retries":0,"settings":SETTINGS,
        "shared_output_protocol":True,"all_asrs_disabled":True,
        "primary_metric":"JRA","secondary_official_metrics":["CA","FA","ECR","EOC","MC","EE"],
        "supplementary_metrics":["full_receipt_ECR","independent_evidence_quality",
             "automatic_acquisition_roles","model_requests","charged_tools","tokens","execution_failures"],
        "paired_contrasts":[["baseline","previous_cdea"],["baseline","question_cdea"],
             ["previous_cdea","question_cdea"]],
        "analysis_scope":"descriptive_development_only",
        "ranking_ablation_claim_allowed":False,
        "historical_results_unchanged":True,"encrypted_raw_trace_archive_required":True,
        "maximum_model_requests":len(assignments)*SETTINGS["models"],
        "maximum_charged_tools":len(assignments)*SETTINGS["tools"]}
    contract=dict(body,contract_id=digest(body))
    write(out,contract)
    print(json.dumps({"cdea_independent_freeze":{"contract_id":contract["contract_id"],
        "old_revision":OLD,"new_revision":NEW,"cases":cases,"planned_runs":len(assignments),
        "native_plan_ids":body["native_plan_ids"],"all_asrs_disabled":True,
        "new_model_requests":0}},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="mode",required=True)
    a=sub.add_parser("cohort")
    for k in ("old","out"):
        a.add_argument("--"+k,type=Path,required=True)
    a=sub.add_parser("freeze")
    for k in ("old","new","cohort","out"):
        a.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.mode=="cohort":
        cohort(a.old,a.out)
    else:
        freeze(a.old,a.new,a.cohort,a.out)
