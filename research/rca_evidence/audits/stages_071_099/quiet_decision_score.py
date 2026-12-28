"""Read only. Reconstruct the exact paired prompts, then reconcile and grade the next action."""
from collections import Counter,defaultdict
from statistics import mean
from pathlib import Path
import json
import os
import re
import sys
import tarfile

from quiet_decision import inputs,FROZEN,COUNT,MARKER,REPO,sha
from blind_event_score import reconcile,estimate
from branch_ledger import SELECT,digest,fold,need,paths
from asrs_scheduling import CORDON,SELECTOR
from overnight_budget import billed_tokens


def outcome(reply,row,grade,parser):
    if reply is None:
        return dict(status="missing")
    usage=reply["usage"]
    answer=parser.parse(reply.get("text") or "")
    info=dict(status="invalid",finish=reply["finish_reason"],tokens=usage["total_tokens"],
              prompt=usage["prompt_tokens"],output=usage["completion_tokens"],
              reasoning=usage["completion_tokens_details"]["reasoning_tokens"],charged=billed_tokens(usage))
    if answer.get("type")!="tool":
        return info
    action,args=answer["action_name"],answer.get("action_input") or {}
    if action=="SelectSymptom":
        return dict(info,status="symptom" if args.get("symptom_id") in row["symptoms"] else "invalid")
    if action!="Submit":
        return dict(info,status="tool",tool=action) if action in row["tools"] else info
    if parser.validate_submit_payload(args):
        return info
    predictions=args["top_3_predictions"]
    first=predictions[0]
    scores=grade(first)
    summary=args["key_evidence_summary"]
    packet=json.JSONDecoder().raw_decode(row["msg"][len(MARKER):])[0]
    cause=first["root_cause"]
    return dict(info,status="right" if scores["JRA"] else "wrong",obj=bool(scores["CA"]),
                mech=bool(scores["FA"]),kind=first["fault_object"].partition("/")[0]
                if first["fault_object"].partition("/")[0] in ("node","app","namespace") else "other",
                family="cordon" if cause==CORDON else "selector" if cause==SELECTOR else "other",
                rank=next((i for i,p in enumerate(predictions,1) if grade(p)["JRA"]),None),
                same_object=first["fault_object"]==row["history"]["fault_object"],
                same_cause=cause==row["history"]["root_cause"],
                node_named=bool(re.search(r"(?<![\w.-])"+re.escape(packet["node_observed"])+r"(?![\w.-])",summary)),
                event_named=bool(re.search(r"\bNodeNotSchedulable\b",summary,re.I)),
                both_named=all(re.search(r"\b"+key+r"\b",summary,re.I)
                               for key in ("NodeNotSchedulable","NodeSchedulable")))



def diagnostic(reply,row,parser,grade=None):
    """Post-score shape only. No recovery, regrading or publication of response text."""
    if reply is None:
        return dict(reason="missing")
    text=reply.get("text") or ""
    parsed=parser.parse(text)
    name=parsed.get("action_name")
    args=parsed.get("action_input") or {}
    detail=dict(action_markers=len(re.findall(r"(?im)^\s*\**action\s*:",text)),
                input_markers=len(re.findall(r"(?im)^\s*\**action\s+input\s*:",text)),
                submit_token=bool(re.search(r"(?i)\bsubmit\b",text)),
                select_token="SelectSymptom" in text,prediction_field="top_3_predictions" in text,
                symptom_field="symptom_id" in text,empty=not bool(text.strip()),
                fence="\x60\x60\x60" in text,
                mentions_selector="node_selector_mismatch" in text,
                mentions_cordon="node_cordon_mismatch" in text)
    if parsed.get("type")!="tool":
        msg=parsed.get("error") or ""
        detail["reason"]=("fields" if msg.startswith("Expected") else
                          "parse_input" if "not a valid object" in msg else "shape_or_tail")
    elif name=="SelectSymptom":
        detail["reason"]="symptom" if args.get("symptom_id") in row["symptoms"] else "symptom_id"
    elif name=="Submit":
        err=parser.validate_submit_payload(args)
        detail["reason"]=("valid_submit" if not err else "summary" if "key_evidence" in err
                          else "count" if "exactly three" in err else "rank" if "rank" in err else "field")
    else:
        detail["reason"]="tool" if name in row["tools"] else "unknown_action"
    # Inspect intact bodies only, without promoting them to actions.
    if detail["reason"]=="fields" and grade:
        try:
            obj=json.loads(text)
        except ValueError:
            obj=None
        valid=isinstance(obj,dict) and not parser.validate_submit_payload(obj)
        detail["standalone_valid_body"]=valid
        if valid:
            detail["body_first_joint"]=bool(grade(obj["top_3_predictions"][0])["JRA"])
    if detail["reason"]=="shape_or_tail":
        clean=parser._markdown_inside.sub(lambda m:f"{m.group(1)}: ",text.strip())
        clean=parser._markdown_outside.sub(lambda m:f"{m.group(1)}: ",clean)
        match=parser._input.search(clean)
        if match:
            body,tail=parser._parse_input(clean[match.end():].lstrip())
            detail["trailing_text"]=bool(tail)
            detail["object_input"]=isinstance(body,dict)
    return detail

def value(cell):
    return None if cell["status"]=="missing" else int(cell["status"]=="right")


def score(panel,bank,replies,judge,parser):
    need([r["prompt_sha256"] for r in replies]==[k for k,p in bank[:len(replies)]],"Reply order changed")
    mapped={r["prompt_sha256"]:r for r in replies}
    stats=defaultdict(Counter)
    ids={}
    details=[]
    pooled=[]
    for i,r in enumerate(panel,1):
        case=tuple(r["case"])
        def grade(p):
            return judge(case,p)
        hist="right" if grade(r["history"])["JRA"] else "wrong"
        names=["plain","evidence"]
        keys=[sha(r["plain"]),sha(r["plain"]+r["msg"])]
        order="plain_first" if i%2 else "evidence_first"
        need([k for k,_ in bank[2*i-2:2*i]]==(keys if i%2 else keys[::-1]),"Pair mismatch")
        cells=[outcome(mapped.get(k),r,grade,parser) for k in keys]
        for c,k in zip(cells,keys):
            if c["status"]=="invalid":
                c["diagnostic"]=diagnostic(mapped[k],r,parser,grade)
        ab=[value(c) for c in cells]
        pooled.append((case,*ab))
        timing="at_decision" if r["n"]==r["start"]+1 else "after_symptom"
        for name,c in zip(names,cells):
            arm=stats[name]
            arm[c["status"]]+=1
            if c["status"]=="missing":
                continue
            for k in ("tokens","prompt","output","reasoning","charged","obj","mech","both_named","event_named","node_named"):
                arm[k]+=int(c.get(k,0))
            if c["status"] in ("right","wrong"):
                arm["submits"]+=1
                arm["joint_in_three"]+=int(c["rank"] is not None)
            arm["finish_"+str(c["finish"])]+=1
        transition=cells[0]["status"]+"_"+cells[1]["status"]
        for key in ("all","history_"+hist,order,timing,
                    "prior_changed" if r["prior_differences"] else "reproduced_all"):
            stats[key][transition]+=1
        details.append(dict(pair=i,case_group=ids.setdefault(case,len(ids)+1),first=order,history=hist,
                       actions=r["steps"],decision=r["n"],available_after=r["start"],
                       earlier_differences=r["prior_differences"],**dict(zip(names,cells))))
    return dict(stats=stats,case_weighted=estimate(pooled),details=details)


def main():
    run,pid=os.environ["EVENT_RUN"],os.environ["EVENT_PLAN"]
    panel,bank,payloads=inputs()
    home=Path(paths(SELECT))
    def load(key):
        return json.loads((home/(key+".json")).read_bytes())
    doc,cut,act=map(load,("journal","opening","activation"))
    fold(doc,cut,SELECT,act["opening_sha256"])
    a=load("approvals/"+pid)
    plan=load("plans/"+pid)
    need(plan["phase"]==76 and a["study_id"]==plan["study_id"]==FROZEN and
         a["plan_document_sha256"]==digest(plan) and act["authorized_plans"][pid]["approval_sha256"]==digest(a),
         "Unexpected batch registration")
    with tarfile.open(Path(os.environ["RUNNER_TEMP"])/"event76.tar.gz","r:gz") as ar:
        files=[m for m in ar.getmembers() if m.name=="v2-run/replies.jsonl"]
        need(len(files)==1 and files[0].isfile() and files[0].size<100_000_000,"Reply stream unavailable")
        raw=[json.loads(l) for l in ar.extractfile(files[0])]
    replies,accounting=reconcile(doc,a,run,bank,payloads,raw,expected=COUNT)
    sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth,prediction_scores
    from runtime.core import OutputParser
    labels={case:load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
            for case in {r["case"] for r in panel}}
    need(all(g.get("fault_object") and g.get("root_cause") for g in labels.values()),"Label missing")
    results=score(panel,bank,replies,lambda case,p:prediction_scores([p],labels[case]),OutputParser())
    used=sum(results["stats"][arm]["charged"] for arm in ("plain","evidence"))
    if accounting["saved"]==accounting["settled"]:
        need(used==accounting["settled_tokens"],"Incomplete usage binding")
    results.update(accounting=accounting)
    details=results.pop("details")
    for k,v in results.items():
        print("RESULT76",k,json.dumps(v,sort_keys=True,separators=(",",":")))
    for r in details:
        print("RESULT76","pair"+str(r["pair"]),json.dumps(r,sort_keys=True,separators=(",",":")))


if __name__=="__main__":
    main()
