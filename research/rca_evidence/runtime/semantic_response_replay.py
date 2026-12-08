"""Post-hoc, label-blind replay of narrowly recoverable presentation defects.

Never modify the archived response, verdict, source text, receipt identity,
file coverage or native gate. Exact whole-line matching only. Length limits
are presentation checks, not semantic evidence. Keep the original rationale
in the private journal; the bounded validation copy is never used as text
evidence. All results are exploratory and require independent confirmation.
"""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path

from performance_semantic_review import validate_response, VERDICTS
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
    if not isinstance(original,dict):
        return None, []
    if checked:=validate_response(packet,original):
        return checked,[]
    repaired=deepcopy(original)
    edits=[]
    def bound_text(obj,key,limit,tag):
        value=obj.get(key)
        if isinstance(value,str) and len(value.strip())>limit:
            obj[key]=value.strip()[:limit]
            edits.append(tag)
    bound_text(repaired,"rationale",300,"rationale_presentation_length")
    files=repaired.get("files")
    if not isinstance(files,list):
        return None,[]
    sources={s["ref"]:s for s in packet["sources"]}
    for item in files:
        if not isinstance(item,dict):
            return None,[]
        bound_text(item,"reason",160,"file_reason_presentation_length")
        ref=item.get("ref")
        if type(ref) is not int or ref not in sources or item.get("status")!="code_mechanism_indicated":
            continue
        quote=item.get("quote")
        start,end=item.get("line_start"),item.get("line_end")
        lines=sources[ref]["text"].splitlines()
        if (type(start) is not int or type(end) is not int or not 1<=start<=end<=len(lines)
                or not isinstance(quote,str) or not quote.strip()):
            continue
        if quote=="\n".join(lines[start-1:end]):
            continue
        width=len(quote.splitlines())
        matches=[i for i in range(len(lines)-width+1) if "\n".join(lines[i:i+width])==quote]
        if len(matches)==1:
            item["line_start"]=matches[0]+1
            item["line_end"]=matches[0]+width
            edits.append("exact_unique_quote_relocated")
    checked=validate_response(packet,repaired)
    if not checked:
        return None,[]
    assert repaired["verdict"]==original["verdict"]
    assert checked["native_acceptance_authorized"] is False
    return checked,sorted(set(edits))


def audit(root, label_root):
    design=verify_design(root/"cohort",root/"views")
    original_rows={}
    replay_rows={}
    reports={}
    for arm in ARMS:
        view=root/"views"/arm
        run=root/"runs"/arm
        rows=verified_attempt_rows(view,run)
        original_rows[arm]=rows
        journal=[json.loads(x) for x in (run/"model.jsonl").read_text().splitlines() if x.strip()]
        counts=Counter()
        edit_counts=Counter()
        repaired=[]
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
        replay_rows[arm]=repaired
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
    return {"scope":"exploratory_posthoc_presentation_recovery_not_new_inference",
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
