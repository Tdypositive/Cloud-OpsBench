"""Post-preparation observability audit, never an online classifier.

Compare exact equivalence classes of selected observable representations.
An empirical ceiling for a projection is not a ceiling for an LLM using
additional observations. No labels, learned thresholds, or per-case
decisions are returned to the diagnostic runtime.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path

from adapters import REPO
from performance_semantic_review import digest
from semantic_comparison_cohort import verified_manifest, load


def representations(packet):
    # Discard observation identifiers and absolute capture times: they are
    # provenance, not a mechanism. Preserve values and exact source text.
    sources=sorted((s["path"],s["text"]) for s in packet["sources"])
    signal={k:v for k,v in packet["signal"].items() if k not in {"ref","window"}}
    return {"displayed_source":digest({"app":packet["app"],"sources":sources}),
            "aggregate_signal":digest({"app":packet["app"],"signal":signal}),
            "combined":digest({"app":packet["app"],"signal":signal,"sources":sources})}


def collision_summary(groups):
    sizes=[Counter(g) for g in groups.values()]
    total=sum(sum(g.values()) for g in sizes)
    mixed=[g for g in sizes if len(g)>1]
    unavoidable=sum(min(g.values()) for g in mixed)
    return {"distinct_representations":len(sizes),"scored_items":total,
            "mixed_label_groups":len(mixed),
            "items_in_mixed_groups":sum(sum(g.values()) for g in mixed),
            "minimum_errors_if_forced_binary_on_this_projection":unavoidable,
            "empirical_oracle_upper_bound":(total-unavoidable)/total if total else None}


def audit(output, cpu_correct):
    manifest=verified_manifest(output)
    groups=defaultdict(lambda:defaultdict(list))
    labels=Counter()
    coverage=Counter()
    for item in manifest["items"]:
        if item["status"]!="ready_for_semantic_review":
            coverage["unready"]+=1
            continue
        truth=cpu_correct(item)
        if truth is None:
            coverage["unscored"]+=1
            continue
        label="cpu_correct" if truth else "cpu_incorrect"
        labels[label]+=1
        packet=load(output/"packets"/(item["item_id"]+".json"))
        for name,key in representations(packet).items():
            groups[name][key].append(label)
    total=sum(labels.values())
    return {"scope":"post_preparation_exact_projection_collisions_not_semantic_accuracy",
            "manifest_id":manifest["manifest_id"],"labels":dict(labels),"coverage":dict(coverage),
            "always_support_cpu_joint_accuracy":labels["cpu_correct"]/total if total else None,
            "projections":{k:collision_summary(g) for k,g in sorted(groups.items())},
            "limits":["no_collision_does_not_establish_semantic_distinguishability",
                      "projection_omits_other_runtime_evidence",
                      "source_text_does_not_establish_deployed_execution",
                      "observed_aggregate_correlation_does_not_establish_causal_order"],
            "live_model_requests":0}


def official_audit(root, output):
    # Freeze and validate inputs before loading the evaluation module.
    verified_manifest(output)
    import sys
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from evaluation import prediction_scores, load_ground_truth
    def cpu_correct(item):
        _,category,name=item["case"].split("/")
        labels=root/"process-label/boutique"/category
        if not (labels/name/"milestone.json").is_file():
            return None
        gt=load_ground_truth(labels,name)
        if not gt.get("fault_object") or not gt.get("root_cause"):
            return None
        return prediction_scores([{"root_cause":"pod_cpu_overload","fault_object":item["target"]}],gt)["JRA"]==1
    return audit(output,cpu_correct)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root",type=Path,default=REPO)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    print(json.dumps(official_audit(args.data_root,args.output),sort_keys=True))


if __name__=="__main__":
    main()
