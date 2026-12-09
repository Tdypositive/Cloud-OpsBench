"""Replay current CDEA progress detection on immutable historical native prefixes.

Offline, label-free during prefix processing. Join frozen official outcomes only
after witness extraction. Native-only replay excludes automatic receipt timing;
therefore a warning is a counterfactual native-prefix signal, not proof it would
have appeared in the full runtime. No semantic error or recovery claim follows.
No raw text, arguments, candidate identities or prompts are exported.
"""
import argparse
from collections import Counter,defaultdict
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

from native_progress import NativeProgress,NO_PROGRESS_INTERVAL
from observation_helpers import action_key,response_status

GENERAL="extended_investigation_without_new_evidence"
KINDS={"tool","internal","submit","invalid","review"}
WARNINGS={GENERAL,"repeated_symptom_selection_without_new_evidence",
          "repeated_invalid_diagnostic_output","repeated_failed_request_without_new_evidence"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def native_prefix(trace):
    state=SimpleNamespace(history=[])
    ledger=SimpleNamespace(entries=[])
    detector=NativeProgress()
    detector.update(state,ledger)
    seen=set()
    counts=Counter()
    witnesses=[]
    longest=streak=0
    candidate=None
    for index,s in enumerate(trace["steps"],1):
        kind=s.get("action_type")
        kind=kind if kind in KINDS else "other"
        name=s.get("action_name")
        args=s.get("action_input")
        error=s.get("error")
        raw=s.get("observation")
        # The detector expects mappings for action inputs. Record malformed
        # historical payloads explicitly; never repair or infer their meaning.
        if args is not None and not isinstance(args,dict):
            counts["nonmapping_action_inputs"]+=1
            args={}
        args=args or {}
        counts["native_steps"]+=1
        counts["steps_"+kind]+=1
        novel=False
        flags=[]
        if kind=="invalid":
            flags.append("invalid_action")
        if error:
            flags.append("action_error")
        if kind=="tool":
            status="error" if error else response_status(raw)
            if status=="observed" and isinstance(raw,str):
                h=sha256(raw.encode()).hexdigest()
                identity=(action_key(name,args),h)
                novel=identity not in seen
                if not novel:
                    flags.append("duplicate_native_receipt")
                seen.add(identity)
                ledger.entries.append({"tool":name,"args":args,"status":"observed",
                                       "error":None,"observation_sha256":h})
                counts["novel_native_receipts"]+=int(novel)
            elif not error:
                flags.append("nonobserved_native_return")
        if kind=="submit":
            rows=args.get("top_3_predictions")
            if isinstance(rows,list) and rows and isinstance(rows[0],dict):
                lead=rows[0]
                if lead.get("rank")==1 and all(isinstance(lead.get(k),str) and lead[k]
                                               for k in ("root_cause","fault_object")):
                    identity=(lead["root_cause"],lead["fault_object"])
                    counts["valid_rank_one_submissions"]+=1
                    if candidate is not None and identity!=candidate:
                        flags.append("rank_one_changed")
                    elif identity==candidate:
                        flags.append("rank_one_repeated")
                    candidate=identity
        streak=0 if novel else streak+1
        longest=max(longest,streak)
        state.history.append(SimpleNamespace(action_type=kind,action_name=name,
                                             action_input=args,error=error))
        warning=detector.update(state,ledger)
        if warning:
            if warning not in WARNINGS:
                raise ValueError("Unexpected progress warning")
            # A warning after the final archived action has no observed next
            # request. Keep separate instead of claiming an intervention.
            counts["warning_"+warning]+=1
            if index<len(trace["steps"]):
                counts["warnings_before_next_native_step"]+=1
                if warning!=GENERAL:
                    counts["specific_warnings_before_next_native_step"]+=1
                else:
                    counts["general_only_warnings_before_next_native_step"]+=1
            else:
                counts["terminal_warning_only"]+=1
            flags.append(warning)
        for flag in flags:
            counts["witness_"+flag]+=1
        if flags:
            witnesses.append({"index":index,"flags":flags,"no_novel_native_receipt_streak":streak,
                              "has_later_native_step":index<len(trace["steps"])})
    return {"counts":dict(counts),"longest_no_novel_native_receipt_streak":longest,
            "witnesses":witnesses}


def full_receipts(path,trace):
    # Baseline lacks the treatment ledger. Its native trace is the original
    # complete tool history; no automatic acquisitions exist in that arm.
    if not (path/"ledger.json").is_file():
        if (path/"observations.json").is_file():
            raise ValueError("Observation archive without ledger")
        return baseline_receipts(trace)
    ledger=read(path/"ledger.json")
    rows=read(path/"observations.json")
    if len(rows)!=len(ledger) or len({r["step"] for r in rows})!=len(rows):
        raise ValueError("Incomplete receipt archive")
    counts=Counter()
    seen=set()
    for r,e in zip(rows,ledger,strict=True):
        raw=r["observation"]
        if (r["step"]!=e["step"] or r["tool"]!=e["tool"] or r["arguments"]!=e["args"]
                or r["error"]!=e["error"] or r["status"]!=e["status"]
                or sha256(raw.encode()).hexdigest()!=r["observation_sha256"]
                or r["observation_sha256"]!=e["observation_sha256"]):
            raise ValueError("Receipt provenance mismatch")
        counts["automatic_receipts"]+=r["step"]<0
        if r["status"]=="observed" and not r["error"]:
            key=(r["tool"],json.dumps(r["arguments"],sort_keys=True),r["observation_sha256"])
            counts["full_observed_receipts"]+=1
            counts["full_exact_repeats"]+=key in seen
            seen.add(key)
    return {k:counts[k] for k in ("automatic_receipts","full_observed_receipts","full_exact_repeats")}


def baseline_receipts(trace):
    seen=set()
    n=repeat=0
    for s in trace["steps"]:
        if s.get("action_type")!="tool" or s.get("error") or response_status(s.get("observation"))!="observed":
            continue
        key=(s["action_name"],json.dumps(s.get("action_input") or {},sort_keys=True),
             sha256(s["observation"].encode()).hexdigest())
        n+=1
        repeat+=key in seen
        seen.add(key)
    return {"automatic_receipts":0,"full_observed_receipts":n,"full_exact_repeats":repeat}


def journal_coverage(path):
    rows=[json.loads(line) for line in (path/"model.jsonl").read_text().splitlines() if line.strip()]
    counts=Counter(model_requests=len(rows))
    for r in rows:
        if isinstance(r.get("prompt"),str):
            if sha256(r["prompt"].encode()).hexdigest()!=r["prompt_sha256"]:
                raise ValueError("Historical prompt hash mismatch")
            counts["full_prompt_rows"]+=1
        counts["response_text_rows"]+=isinstance(r.get("text"),str)
    return {k:counts[k] for k in ("model_requests","full_prompt_rows","response_text_rows")}


def audit(runs,aggregate,round_id,out):
    plan=read(runs/"plan.json")
    keys=[(a["case"],arm) for a in plan["assignments"] for arm in a["arms"]]
    if len(keys)!=len(set(keys)) or len(keys)!={"seventh":48,"eighth":32}[round_id]:
        raise ValueError("Unexpected historical assignment coverage")
    packets=[]
    # Do not access score labels during chronology/witness processing.
    for case,arm in keys:
        path=runs/case/arm
        result=read(path/"result.json")
        trace=read(path/"trace.json")
        row=native_prefix(trace)
        receipt=full_receipts(path,trace)
        journal=journal_coverage(path)
        if result["model_calls"]!=journal["model_requests"]:
            raise ValueError("Model journal accounting mismatch")
        row.update(case=case,arm=arm,accepted=result["status"]=="accept",
                   receipts=receipt,journal=journal,
                   replay_scope=("native_prefix_only_automatic_timing_excluded"
                                 if receipt["automatic_receipts"] else "native_prefix_no_automatic_receipts"))
        packets.append(row)
    score=read(aggregate/"score.json")
    rows=score["per_case_official_metrics" if round_id=="seventh" else "per_case_metrics"]
    metrics={(r["case"],r["arm"]):r["metrics"] for r in rows}
    if len(rows)!=len(metrics) or set(metrics)!=set(keys):
        raise ValueError("Official scoring coverage mismatch")
    groups=defaultdict(Counter)
    for r in packets:
        m=metrics[(r["case"],r["arm"])]
        r["official_jra"]=m["JRA"]
        r["official_ecr"]=m["ECR"]
        r["semantic_error_classification"]="not_adjudicated"
        c=groups[r["arm"]]
        c["runs"]+=1
        c["accepted_correct"]+=r["accepted"] and m["JRA"]==1
        c["accepted_wrong"]+=r["accepted"] and m["JRA"]!=1
        c["unaccepted"]+=not r["accepted"]
        c["runs_with_automatic_receipts"]+=r["receipts"]["automatic_receipts"]>0
        n=r["counts"].get("warnings_before_next_native_step",0)
        specific=r["counts"].get("specific_warnings_before_next_native_step",0)
        general=r["counts"].get("general_only_warnings_before_next_native_step",0)
        c["runs_with_replayed_warning"]+=n>0
        c["runs_with_specific_warning"]+=specific>0
        c["runs_with_general_only_warning"]+=general>0 and specific==0
        c["longest_no_novel_native_receipt_streak"]=max(c["longest_no_novel_native_receipt_streak"],
                                                         r["longest_no_novel_native_receipt_streak"])
        c.update(r["counts"])
        c.update(r["receipts"])
        c.update(r["journal"])
        print(json.dumps({"history_step_row":{k:v for k,v in r.items() if k!="witnesses"}},sort_keys=True))
    summary={"round":round_id,"runs":len(packets),"arms":{a:dict(c) for a,c in sorted(groups.items())},
             "interval":NO_PROGRESS_INTERVAL,"new_model_requests":0,"new_tool_calls":0,
             "semantic_adjudicated_runs":0,"scope":"retrospective_native_prefix_not_live_intervention"}
    out.write_text(json.dumps({"summary":summary,"rows":packets},indent=2,sort_keys=True))
    print(json.dumps({"history_step_summary":summary},sort_keys=True))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--aggregate",type=Path,required=True)
    p.add_argument("--round",choices=("seventh","eighth"),required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    audit(a.runs,a.aggregate,a.round,a.out)
