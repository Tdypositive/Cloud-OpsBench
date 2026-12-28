"""Separate bounded positive source observations from complete assessments.

A verified quotation is evidence of source contents, not proof that the
operation caused the observed incident. Missing files remain unknown.
No label access, model dispatch, global verdict repair or native gate change.
"""
from collections import Counter
import json
from pathlib import Path

from semantic_partial_evidence import inspect_partial
from semantic_comparison_ablation import ARMS, verify_design
from semantic_comparison_cohort import load
from semantic_comparison_run import verified_attempt_rows
from semantic_response_normalization import normalize_response
from semantic_response_audit import diagnose


def audit(root,label_root):
    design=verify_design(root/"cohort",root/"views")
    report={}
    frozen={}
    for arm in ARMS:
        view=root/"views"/arm
        run=root/"runs"/arm
        rows=verified_attempt_rows(view,run)
        journal=[json.loads(x) for x in (run/"model.jsonl").read_text().splitlines() if x.strip()]
        totals=Counter()
        combinations=Counter()
        selected=[]
        for item,status in rows:
            if status!="invalid_response":
                continue
            attempt=load(run/"attempts"/(item["item_id"]+".json"))
            packet=load(view/"packets"/(item["item_id"]+".json"))
            record=journal[attempt["request_round"]-1]
            try:
                answer=json.loads(record.get("text"))
            except (TypeError,json.JSONDecodeError):
                answer=None
            if normalize_response(packet,answer):
                continue
            totals["remaining_invalid"]+=1
            reasons=diagnose(packet,record)
            combinations[tuple(reasons)]+=1
            partial=inspect_partial(packet,answer)
            kind="no_bound_local_indication"
            if partial:
                totals["bound_partial_assessment"]+=1
                if partial["unreviewed_source_count"]:
                    totals["incomplete_valid_file_coverage"]+=1
                if partial["code_indications"]:
                    totals["has_exact_local_code_indication"]+=1
                    kind="exact_local_indication"
                if partial["resource_claim_conflicts_with_local_indication"]:
                    totals["conflicting_resource_claim"]+=1
                for name,count in partial["issues"].items():
                    totals[name]+=count
            selected.append((item,kind))
        report[arm]={"counts":dict(totals),"original_failure_combinations":[
            {"issues":list(k),"count":n} for k,n in sorted(combinations.items())]}
        frozen[arm]=selected
    # Only after all label-blind assessments: supplementary group totals.
    import sys
    sys.path.insert(0,str(label_root/"agents/cloudops_skill_agent"))
    from evaluation import prediction_scores,load_ground_truth
    for arm,rows in frozen.items():
        counts=Counter()
        for item,kind in rows:
            _,category,name=item["case"].split("/")
            labels=label_root/"process-label/boutique"/category
            gt=load_ground_truth(labels,name)
            label="unscored"
            if gt.get("fault_object") and gt.get("root_cause"):
                label="cpu_correct" if prediction_scores([{"root_cause":"pod_cpu_overload",
                    "fault_object":item["target"]}],gt)["JRA"]==1 else "cpu_incorrect"
            counts[(label,kind)]+=1
        report[arm]["posthoc_groups"]=[{"label":l,"partial_kind":k,"count":n}
                                      for (l,k),n in sorted(counts.items())]
    return {"scope":"remaining_invalid_local_indication_audit_not_verdict_repair",
            "design_id":design["design_id"],"arms":report,"new_model_calls":0,
            "native_acceptance_authorized":False}


if __name__=="__main__":
    import argparse
    from adapters import REPO
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.root,REPO),sort_keys=True))
