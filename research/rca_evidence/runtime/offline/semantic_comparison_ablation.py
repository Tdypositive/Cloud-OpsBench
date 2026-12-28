"""Paired evidence ablation for the independent comparison experiment.

The three views derive from a single verified full manifest. They differ
only in available evidence, never in instructions, labels, case selection,
or the model/token settings. No provider request is made in this module.
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from performance_semantic_review import digest, review_prompt
from semantic_comparison_cohort import verified_manifest, load, write, assess_responses, summarize

ARMS=("signal_only","signal_code","full_context")


def project(packet, arm):
    if arm not in ARMS:
        raise ValueError("Unknown evidence view")
    result=deepcopy(packet)
    if arm=="signal_only":
        result["sources"]=[]
    if arm!="full_context":
        result["optional_context"]={"observations":[],"conflicting_requests_withheld":0,
            "additional_observations_omitted":0,"scope":"optional_context_not_causal_or_negative_evidence"}
    result.pop("packet_id")
    result["packet_id"]=digest(result)
    return result


def prepare(cohort, output):
    parent=verified_manifest(cohort)
    if parent["scope"]!="native_observation_cohort_not_agent_trajectory":
        raise ValueError("Ablation requires a full native cohort")
    output.mkdir(parents=True,exist_ok=False)
    views={}
    for arm in ARMS:
        dest=output/arm
        (dest/"packets").mkdir(parents=True)
        items=[]
        for original in parent["items"]:
            item=deepcopy(original)
            if item["status"]=="ready_for_semantic_review":
                packet=project(load(cohort/"packets"/(item["item_id"]+".json")),arm)
                item.update(packet_id=packet["packet_id"],source_count=len(packet["sources"]),
                    prompt_sha256=sha256(review_prompt(packet).encode()).hexdigest())
                write(dest/"packets"/(item["item_id"]+".json"),packet)
            items.append(item)
        manifest={"schema":1,"scope":"paired_evidence_ablation","parent_manifest_id":parent["manifest_id"],
                  "arm":arm,"items":items,"counts":{"ready":sum(i["status"]=="ready_for_semantic_review" for i in items),
                  "source_files":sum(i.get("source_count",0) for i in items)}}
        manifest["manifest_id"]=digest(manifest)
        write(dest/"manifest.json",manifest)
        verified_manifest(dest)
        views[arm]=manifest["manifest_id"]
    design={"schema":1,"parent_manifest_id":parent["manifest_id"],"views":views}
    design["design_id"]=digest(design)
    write(output/"design.json",design)
    return design


def verify_design(cohort, output):
    parent=verified_manifest(cohort)
    design=load(output/"design.json")
    if design["design_id"]!=digest({k:v for k,v in design.items() if k!="design_id"}):
        raise ValueError("Design identity mismatch")
    if design["parent_manifest_id"]!=parent["manifest_id"] or set(design["views"])!=set(ARMS):
        raise ValueError("Design parent or arms mismatch")
    for arm in ARMS:
        view=verified_manifest(output/arm)
        if (view["manifest_id"]!=design["views"][arm] or view["arm"]!=arm
                or view["parent_manifest_id"]!=parent["manifest_id"]):
            raise ValueError("View binding mismatch")
        if len(view["items"])!=len(parent["items"]):
            raise ValueError("Unpaired evidence views")
        for original,item in zip(parent["items"],view["items"]):
            expected=deepcopy(original)
            if original["status"]=="ready_for_semantic_review":
                packet=project(load(cohort/"packets"/(original["item_id"]+".json")),arm)
                expected.update(packet_id=packet["packet_id"],source_count=len(packet["sources"]),
                    prompt_sha256=sha256(review_prompt(packet).encode()).hexdigest())
                if load(output/arm/"packets"/(item["item_id"]+".json"))!=packet:
                    raise ValueError("Evidence projection mismatch")
            if item!=expected:
                raise ValueError("Item mismatch")
    return design


def paired_summary(rows_by_arm, cpu_correct):
    """Use common item IDs and distinguish no answer from uncertainty."""
    if set(rows_by_arm)!=set(ARMS):
        raise ValueError("Missing arm")
    ids=[i["item_id"] for i,_ in rows_by_arm[ARMS[0]]]
    if len(ids)!=len(set(ids)):
        raise ValueError("Duplicate item")
    for arm in ARMS:
        if [i["item_id"] for i,_ in rows_by_arm[arm]]!=ids:
            raise ValueError("Unpaired response rows")
    truths={i["item_id"]:cpu_correct(i) for i,_ in rows_by_arm[ARMS[0]]}
    results={arm:summarize(rows_by_arm[arm],lambda i:truths[i["item_id"]]) for arm in ARMS}
    transitions={}
    from collections import Counter
    for old,new in zip(ARMS,ARMS[1:]):
        counts=Counter()
        for (item,a),(_,b) in zip(rows_by_arm[old],rows_by_arm[new]):
            truth=truths[item["item_id"]]
            label="cpu_correct" if truth is True else "cpu_incorrect" if truth is False else "unscored"
            counts[(label,a,b)]+=1
        transitions[old+"_to_"+new]=[{"label":l,"before":a,"after":b,"count":n}
            for (l,a,b),n in sorted(counts.items())]
    return {"arms":results,"paired_transitions":transitions,
            "scope":"paired_comparison_not_agent_accuracy","planned_items":len(ids)}


def score(root, cohort, output, runs):
    design=verify_design(cohort,output)
    from semantic_comparison_run import verified_attempt_rows
    rows={}
    settings=[]
    for arm in ARMS:
        path=runs/arm
        plan=load(path/"plan.json")
        if plan["manifest_id"]!=design["views"][arm]:
            raise ValueError("Run manifest mismatch")
        settings.append(tuple(plan[k] for k in ("model","temperature","review_tokens","max_requests")))
        rows[arm]=verified_attempt_rows(output/arm,path)
    if len(set(settings))!=1:
        raise ValueError("Unequal experimental model or budget settings")
    # Evaluation labels are read only after all three response bundles verify.
    import sys
    sys.path.insert(0,str(root/"agents/cloudops_skill_agent"))
    from evaluation import prediction_scores, load_ground_truth
    def correct(item):
        _,category,name=item["case"].split("/")
        labels=root/"process-label/boutique"/category
        if not (labels/name/"milestone.json").is_file():
            return None
        gt=load_ground_truth(labels,name)
        if not gt.get("fault_object") or not gt.get("root_cause"):
            return None
        return prediction_scores([{"root_cause":"pod_cpu_overload","fault_object":item["target"]}],gt)["JRA"]==1
    return paired_summary(rows,correct)|{"design_id":design["design_id"],"live_model_requests":0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=("prepare","score"))
    parser.add_argument("--cohort",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--runs",type=Path)
    from adapters import REPO
    parser.add_argument("--data-root",type=Path,default=REPO)
    args=parser.parse_args()
    if args.mode=="score" and args.runs is None:
        parser.error("score requires --runs")
    result=prepare(args.cohort,args.output) if args.mode=="prepare" else score(args.data_root,args.cohort,args.output,args.runs)
    print(json.dumps(result,sort_keys=True))


if __name__=="__main__":
    main()
