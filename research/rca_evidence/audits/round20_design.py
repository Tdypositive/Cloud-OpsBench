"""Round 20 paired development rerun after evidence acquisition relevance and review efficiency changes.

Repeat the entire predeclared Round 19 case set without outcome-based exclusion.
No selection by outcomes, no resume or historical-score replacement. This
is an adaptive development experiment, not an independent held-out test.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from native_main_experiment import ARMS,CONTRASTS,digest,verify_plan,envelope
from native_independent_evidence import RUBRIC,CONDITIONS,VERDICTS

PARENT_PLAN_ID="da046cfa2cdb8c0b7c9f061ed03de322d369a4dbed470af766264d9d78465a33"
PARENT_RUN_ID=48764168057
SEED=20261210
SETTINGS={"tools":200,"models":200,"diagnostic_tokens":4096,"review_tokens":16384}

def read(p):
    return json.loads(p.read_bytes())

def write(p,obj):
    with p.open("x",encoding="utf-8") as f:
        json.dump(obj,f,sort_keys=True,indent=2,ensure_ascii=False)

def verify_parent(p):
    assert p["plan_id"]==PARENT_PLAN_ID
    assert digest({k:v for k,v in p.items() if k!="plan_id"})==PARENT_PLAN_ID
    assert tuple(p["arms"])==ARMS and len(p["assignments"])==4
    assert all(set(a["arms"])==set(ARMS) for a in p["assignments"])
    assert p["settings"]==SETTINGS and p["seed"]==SEED
    assert p["model"]=="qwen3.8-flash" and p["temperature"]==0 and p["qwen"] is False
    assert p["provider_timeout_seconds"]==300 and p["automatic_retries"]==0 and p["shared_output_protocol"] is True
    cases=[a["case"] for a in p["assignments"]]
    assert len(set(cases))==4
    assert sorted(c.split("/")[1] for c in cases)==["codedefect","codedefect","performance","performance"]
    return cases

def cohort(runs,out):
    p=read(runs/"plan.json")
    cases=verify_parent(p)
    body={"schema":1,"purpose":"development_only_not_confirmatory_test","cases":cases,
          "note":"Round 20 repeats all four predeclared Round 19 cases. All four historical development cases, without outcome-based exclusion. Not held out.",
          "provenance":{"selection":"entire_parent_case_set_without_outcome_selection",
            "parent_plan_id":PARENT_PLAN_ID,"parent_run_id":PARENT_RUN_ID,
            "parent_plan_sha256":sha256((runs/"plan.json").read_bytes()).hexdigest(),
            "parent_plan":p,"certified_held_out":False}}
    write(out,body)
    print(json.dumps({"round20_cohort":{"selected":cases,"selection":body["provenance"]["selection"],"new_model_requests":0}},sort_keys=True))

def freeze(cohort_path,plan_path,out):
    c,p=read(cohort_path),read(plan_path)
    verify_plan(ROOT,p)
    v=c["provenance"]
    assert v["parent_plan_id"]==PARENT_PLAN_ID and v["parent_run_id"]==PARENT_RUN_ID
    chosen=verify_parent(v["parent_plan"])
    assert c["cases"]==chosen and v["certified_held_out"] is False
    assert v["selection"]=="entire_parent_case_set_without_outcome_selection"
    assert p["assignments"]==v["parent_plan"]["assignments"], "Case fingerprints or assignment order differ"
    assert p["cohort_sha256"]==sha256(cohort_path.read_bytes()).hexdigest()
    assert p["settings"]==SETTINGS and p["seed"]==SEED and tuple(p["arms"])==ARMS
    assert p["model"]=="qwen3.8-flash" and p["temperature"]==0 and p["qwen"] is False
    assert p["shared_output_protocol"] is True and p["provider_timeout_seconds"]==300 and p["automatic_retries"]==0
    body={"schema":1,"purpose":"acquisition_relevance_and_review_efficiency_development_not_confirmatory","plan_id":p["plan_id"],
          "revision":p["code_revision"],"cohort_sha256":p["cohort_sha256"],"parent_plan_id":PARENT_PLAN_ID,
          "cohort_case_set_digest":digest(sorted(chosen)),"model":p["model"],"temperature":p["temperature"],
          "settings":SETTINGS,"provider_timeout_seconds":300,"parent_provider_timeout_seconds":300,"thinking_parameter":"omitted","shared_output_protocol":True,
          "official_accuracy":["JRA","CA","FA"],"independent_evidence_conditions":list(CONDITIONS),
          "independent_rubric":RUBRIC,"independent_verdicts":sorted(VERDICTS),
          "paired_contrasts":[list(x) for x in CONTRASTS],
          "prespecified_diagnostics":["correct_terminal_draft_rejection_rate","wrong_accept_count","incident_assisted_acceptance_count","incident_review_requests","token_usage","charged_tools","execution_failures","automatic_acquisition_roles","identity_only_reads","terminal_draft_correctness"],
          "paired_bootstrap":{"seed":SEED,"resamples":10000,"interval":0.95,"scope":"descriptive_development_only"},
          "historical_results_unchanged":True,"efficiency_probe_run_id":48784624067,"efficiency_response_audit_run_id":48786104894,"scope_audit_run_id":48790345890,**envelope(p)}
    contract=dict(body,analysis_id=digest(body))
    write(out,contract)
    print(json.dumps({"round20_freeze":{"plan_id":p["plan_id"],"analysis_id":contract["analysis_id"],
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
