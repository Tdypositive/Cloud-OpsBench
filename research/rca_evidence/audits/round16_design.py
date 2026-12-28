"""Round 16 offline cohort and analysis contract; no provider or score reads.

Reconcile the case identities from known historical plans, plus existing
literal reference exclusion, before deterministic Hard-only sampling.
Not a certified held-out dataset. Historical freeze guards stay unchanged.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from expanded_native_cohort import build,select,TRACKED_CACHE,HARD_CATEGORIES
from native_main_experiment import ARMS,CONTRASTS,digest,verify_plan,envelope
from native_independent_evidence import RUBRIC,CONDITIONS,VERDICTS

SEED=20261209
SIZE=12
HISTORY={
    7:(48113053980,48),8:(48159539096,32),9:(48258036185,48),
    10:(48277133714,12),11:(48296197727,12),12:(48320520490,12),
    13:(48351502991,12),14:(48485667702,12),15:(48494911061,12),
}

def read(p):
    return json.loads(p.read_bytes())

def write(p,obj):
    with p.open("x",encoding="utf-8") as f:
        json.dump(obj,f,sort_keys=True,indent=2,ensure_ascii=False)

def cohort(history,out):
    base=build(ROOT)
    v=base["provenance"]
    tracked=subprocess.check_output(["git","-C",str(ROOT),"ls-files","-z"]).decode().split("\0")
    hard={m.group(1) for p in tracked if (m:=TRACKED_CACHE.fullmatch(p)) and m.group(1).split("/")[1] in HARD_CATEGORIES}
    excluded=set(v["known_reference_exclusions"])
    sources={}
    prior=set()
    for number,(run_id,expected) in HISTORY.items():
        path=history/str(number)/"plan.json"
        raw=path.read_bytes()
        p=json.loads(raw)
        assignments=p["assignments"]
        cases=[a["case"] for a in assignments]
        assert cases and len(cases)==len(set(cases)) and all(re.fullmatch(r"boutique/[a-z_]+/[0-9]+",c) for c in cases)
        planned=sum(len(a["arms"]) for a in assignments)
        assert planned==expected,(number,planned,expected)
        prior.update(cases)
        sources[str(number)]={"run_id":run_id,"sha256":sha256(raw).hexdigest(),"planned_runs":planned,"cases":sorted(cases)}
    excluded.update(prior)
    selected,quotas=select(hard,excluded,size=SIZE,seed=SEED)
    assert len(selected)==SIZE and not set(selected)&excluded and set(quotas)==HARD_CATEGORIES
    v.update(selection="round16_known_history_excluded_hard_stratified",
             known_reference_exclusions=sorted(excluded),excluded_count=len(excluded),
             historical_plan_sources=sources,known_previously_planned_cases=sorted(prior),
             eligible_count=len(hard-excluded),
             eligible_by_category=dict(sorted(Counter(c.split("/")[1] for c in hard-excluded).items())),
             sample_by_category=quotas,
             certified_held_out=False)
    v["limitations"].append("Historical plan reconciliation covers rounds 7-15 plus literal references, not all possible exposure.")
    base.update(cases=selected,note="Round 16: new to reconciled known plans and literal references; Hard-only development, not certified held out.")
    write(out,base)
    print(json.dumps({"round16_cohort":{"cases":selected,"eligible":v["eligible_by_category"],"sample":quotas,
        "historical_plans":len(sources),"previously_planned_unique_cases":len(prior),
        "known_reference_excluded_hard_cases":len(hard&excluded),"certified_held_out":False,
        "new_model_requests":0}},sort_keys=True))

def freeze(cohort_path,plan_path,out):
    c,p=read(cohort_path),read(plan_path)
    verify_plan(ROOT,p)
    v=c["provenance"]
    cases=[a["case"] for a in p["assignments"]]
    assert v["selection"]=="round16_known_history_excluded_hard_stratified"
    assert set(v["historical_plan_sources"])==set(map(str,HISTORY))
    assert len(cases)==SIZE and set(cases)==set(c["cases"]) and not set(cases)&set(v["known_reference_exclusions"])
    assert p["cohort_sha256"]==sha256(cohort_path.read_bytes()).hexdigest()
    assert p["model"]=="qwen3.8-flash" and p["temperature"]==0.0 and p["qwen"] is False
    assert p["shared_output_protocol"] is True and p["seed"]==SEED
    assert p["settings"]=={"tools":200,"models":200,"diagnostic_tokens":4096,"review_tokens":4096}
    assert tuple(p["arms"])==ARMS and p["automatic_retries"]==0 and p["provider_timeout_seconds"]==60
    protocol=ROOT/"research/rca_evidence/archive/native_pilots/ROUND16_DEVELOPMENT_PROTOCOL.md"
    body={"schema":1,"purpose":"hard_development_not_confirmatory","plan_id":p["plan_id"],
        "revision":p["code_revision"],"cohort_sha256":p["cohort_sha256"],
        "protocol_sha256":sha256(protocol.read_bytes()).hexdigest(),
        "cohort_case_set_digest":digest(sorted(cases)),
        "model":p["model"],"temperature":p["temperature"],"settings":p["settings"],
        "thinking_parameter":"omitted","shared_output_protocol":True,
        "official_accuracy":["JRA","CA","FA"],"independent_evidence_conditions":list(CONDITIONS),
        "independent_rubric":RUBRIC,"independent_verdicts":sorted(VERDICTS),
        "paired_contrasts":[list(x) for x in CONTRASTS],
        "paired_bootstrap":{"seed":SEED,"resamples":10000,"interval":0.95,"scope":"descriptive_development_only"},
        **envelope(p)}
    contract=dict(body,analysis_id=digest(body))
    write(out,contract)
    print(json.dumps({"round16_freeze":{"plan_id":p["plan_id"],"analysis_id":contract["analysis_id"],
        "revision":p["code_revision"],**envelope(p),"new_model_requests":0}},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="mode",required=True)
    a=sub.add_parser("cohort")
    a.add_argument("--history",type=Path,required=True)
    a.add_argument("--out",type=Path,required=True)
    a=sub.add_parser("freeze")
    for k in ("cohort","plan","out"):
        a.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    if a.mode=="cohort":
        cohort(a.history,a.out)
    else:
        freeze(a.cohort,a.plan,a.out)
