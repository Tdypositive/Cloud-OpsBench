"""Prepare a separate sample by identity, without outcome-based selection.

Excludes the full frozen ninth cohort (including the tenth regression subset)
and known literal references. Earlier automated scans, skill construction and
untracked history are not fully reconciled. Never label this certified held-out.
No model calls or source/label inspection during selection.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
from expanded_native_cohort import build,select,TRACKED_CACHE,HARD_CATEGORIES

SEED=20261210

def main(prior,out):
    old=json.loads(prior.read_bytes())
    original=old["cases"]
    if len(original)!=12 or len(set(original))!=12 or Counter(c.split("/")[1] for c in original)!={"codedefect":10,"performance":2}:
        raise ValueError("Expected original twelve-case development cohort")
    exposed=build(ROOT,prior)["provenance"]
    tracked=subprocess.check_output(["git","-C",str(ROOT),"ls-files","-z"]).decode().split("\0")
    population={m.group(1) for path in tracked if (m:=TRACKED_CACHE.fullmatch(path))
                and m.group(1).split("/")[1] in HARD_CATEGORIES}
    if not set(original)<=population:
        raise ValueError("Prior cases outside population")
    excluded=set(original)|set(exposed["known_reference_exclusions"])
    cases,quotas=select(population,excluded,size=12,seed=SEED)
    assert not set(cases)&excluded and len(cases)==12
    cohort={"schema":1,"purpose":"development_only_not_confirmatory_test",
        "note":"Separate fresh-to-known-development candidate sample; not certified held-out and not authorized for paid execution.",
        "cases":cases,"provenance":{"seed":SEED,"selection":"stratified_seeded_identity_only_exclude_original_development_and_literal_references",
        "prior_cohort_sha256":sha256(prior.read_bytes()).hexdigest(),
        "known_reference_exclusions":sorted(excluded),"eligible_count":len(population-excluded),
        "sample_by_category":quotas,"reference_sources":exposed["reference_sources"],
        "oversize_text_not_scanned":exposed["oversize_text_not_scanned"],
        "skill_files_sha256":exposed["skill_files_sha256"],
        "limitations":exposed["limitations"],"certified_held_out":False,
        "paid_execution_authorized":False}}
    with out.open("x",encoding="utf-8") as f:
        json.dump(cohort,f,sort_keys=True,indent=2)
    print(json.dumps({"fresh_candidate_inventory":{"selected":len(cases),"planned_runs":4*len(cases),
        "eligible":len(population-excluded),"sample_by_category":quotas,"prior_overlap":0,
        "literal_exposure_overlap":0,"certified_held_out":False,"new_model_requests":0,
        "paid_execution_authorized":False}},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--prior",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    main(a.prior,a.out)
