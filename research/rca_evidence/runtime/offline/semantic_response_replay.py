"""Post-hoc, label-blind replay of narrowly recoverable presentation defects.

Never modify the archived response, verdict, source text, receipt identity,
file coverage or native gate. Exact whole-line matching only. Length limits
are presentation checks, not semantic evidence. Keep the original rationale
in the private journal; the bounded validation copy is never used as text
evidence. All results are exploratory and require independent confirmation.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from performance_semantic_review import VERDICTS
from semantic_response_normalization import normalize_response
from asrs_semantic_stop import packet_qualification
from semantic_comparison_ablation import ARMS, paired_summary, verify_design
from semantic_comparison_cohort import load
from semantic_comparison_run import verified_attempt_rows


def replay(packet, record):
    if record.get("status")!="received" or record.get("finish_reason")!="stop":
        return None, []
    try:
        original=json.loads(record.get("text"))
    except (TypeError,json.JSONDecodeError):
        return None, []
    checked=normalize_response(packet,original)
    if checked is None:
        return None,[]
    return checked,checked["normalization_edits"]


def audit(root, label_root):
    design=verify_design(root/"cohort",root/"views")
    original_rows={}
    replay_rows={}
    reports={}
    qualification_rows={}
    for arm in ARMS:
        view=root/"views"/arm
        run=root/"runs"/arm
        rows=verified_attempt_rows(view,run)
        original_rows[arm]=rows
        journal=[json.loads(x) for x in (run/"model.jsonl").read_text().splitlines() if x.strip()]
        counts=Counter()
        edit_counts=Counter()
        repaired=[]
        qualifications=[]
        for item,status in rows:
            new=status
            if status=="invalid_response":
                attempt=load(run/"attempts"/(item["item_id"]+".json"))
                packet=load(view/"packets"/(item["item_id"]+".json"))
                checked,edits=replay(packet,journal[attempt["request_round"]-1])
                if checked:
                    assert edits
                    new=checked["comparative_verdict"]
                    counts["recovered"]+=1
                    edit_counts.update(edits)
                else:
                    counts["still_invalid"]+=1
            counts["original_valid" if status in VERDICTS else "original_invalid"]+=1
            repaired.append((item,new))
            attempt=load(run/"attempts"/(item["item_id"]+".json"))
            packet=load(view/"packets"/(item["item_id"]+".json"))
            checked,_=replay(packet,journal[attempt["request_round"]-1])
            local=packet_qualification(packet,checked)
            qualifications.append((item,"local_review_eligible" if local["qualified"] else "not_locally_eligible"))
        replay_rows[arm]=repaired
        qualification_rows[arm]=qualifications
        reports[arm]={"counts":dict(counts),"recovery_edit_counts":dict(edit_counts)}
    # All corrections were frozen before importing any evaluation labels.
    import sys
    sys.path.insert(0,str(label_root/"agents/cloudops_skill_agent"))
    from evaluation import prediction_scores,load_ground_truth
    def correct(item):
        _,category,name=item["case"].split("/")
        labels=label_root/"process-label/boutique"/category
        if not (labels/name/"milestone.json").is_file():
            return None
        gt=load_ground_truth(labels,name)
        if not gt.get("fault_object") or not gt.get("root_cause"):
            return None
        return prediction_scores([{"root_cause":"pod_cpu_overload","fault_object":item["target"]}],gt)["JRA"]==1
    qualification={}
    for arm,rows in qualification_rows.items():
        totals=Counter()
        for item,status in rows:
            label=correct(item)
            totals[("cpu_correct" if label is True else "cpu_incorrect" if label is False else "unscored",status)]+=1
        qualification[arm]=[{"label":l,"status":s,"count":n} for (l,s),n in sorted(totals.items())]
    return {"scope":"exploratory_posthoc_presentation_recovery_not_new_inference",
            "semantic_stop_packet_qualification":{"scope":"necessary_local_comparison_only_native_competition_and_review_not_replayed",
                                                  "arms":qualification},
            "design_id":design["design_id"],"recovery":reports,
            "original":paired_summary(original_rows,correct),
            "replayed":paired_summary(replay_rows,correct),
            "native_acceptance_authorized":False,"new_model_calls":0}


if __name__=="__main__":
    from adapters import REPO
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.root,REPO),sort_keys=True))
