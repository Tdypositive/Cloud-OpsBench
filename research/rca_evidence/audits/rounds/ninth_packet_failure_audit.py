"""Offline diagnostics of exact ninth-round code review packets, no semantic verdict changes."""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace
import sys

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def classify(packet,response):
    from code_semantic_review import CAUSES,validate_response
    keys={"packet_id","verdict","selected_cause","files","effect_id","effect_quote","rationale"}
    if not isinstance(response,dict):
        return ["not_json_object"],False,0
    if set(response)!=keys:
        return ["response_key_set_mismatch"],False,0
    flags=set()
    if response["packet_id"]!=packet["packet_id"]:
        flags.add("packet_id_mismatch")
    if response["verdict"] not in ("code_more_supported","other_more_supported","undetermined"):
        flags.add("invalid_verdict")
    if not isinstance(response["rationale"],str) or not 1<=len(response["rationale"].strip())<=600:
        flags.add("rationale_length_or_type")
    if not isinstance(response["files"],list):
        return sorted(flags|{"files_not_list"}),False,0
    source={s["ref"]:s for s in packet["sources"]}
    seen=set()
    positive=[]
    unknown=0
    repaired=deepcopy(response)
    relocations=0
    for i,row in enumerate(response["files"]):
        if not isinstance(row,dict) or set(row)!={"ref","status","cause","line_start","line_end","quote","reason"}:
            flags.add("file_key_set_mismatch")
            continue
        ref=row["ref"]
        if type(ref) is not int or ref not in source or ref in seen:
            flags.add("foreign_duplicate_or_nonnumeric_file_ref")
            continue
        seen.add(ref)
        if not isinstance(row["reason"],str) or not 1<=len(row["reason"].strip())<=200:
            flags.add("file_reason_length_or_type")
        if row["status"]=="mechanism_indicated":
            cause,start,end,quote=[row[k] for k in ("cause","line_start","line_end","quote")]
            if not isinstance(cause,str) or cause not in CAUSES:
                flags.add("unknown_code_cause")
            positive.append(cause)
            lines=source[ref]["text"].splitlines()
            bounds=type(start) is int and type(end) is int and 1<=start<=end<=len(lines)
            if not bounds:
                flags.add("source_line_bounds")
            if not isinstance(quote,str) or not quote.strip():
                flags.add("missing_source_quote")
            elif not bounds or quote!="\n".join(lines[start-1:end]):
                flags.add("source_exact_line_quote_mismatch")
                # Exact full-line quote, one occurrence only, same receipt.
                q=quote.split("\n")
                hits=[j for j in range(len(lines)-len(q)+1) if lines[j:j+len(q)]==q]
                if len(hits)==1:
                    repaired["files"][i].update(line_start=hits[0]+1,line_end=hits[0]+len(q))
                    relocations+=1
        elif row["status"] in ("no_specific_mechanism","unknown"):
            if any(row[k] is not None for k in ("cause","line_start","line_end","quote")):
                flags.add("nonpositive_file_nonnull_fields")
            unknown+=row["status"]=="unknown"
        else:
            flags.add("invalid_file_status")
    if seen!=set(source):
        flags.add("incomplete_file_coverage")
    cause=response["selected_cause"]
    if response["verdict"]=="code_more_supported":
        if not isinstance(cause,str) or cause not in CAUSES or not positive:
            flags.add("unsupported_selected_cause")
        if any(c!=cause for c in positive):
            flags.add("multiple_or_inconsistent_positive_causes")
        if unknown:
            flags.add("unknown_files_in_positive_verdict")
        effects={e["id"]:e for e in packet["effects"]}
        idx=response["effect_id"]
        quote=response["effect_quote"]
        if type(idx) is not int or idx not in effects or not effects[idx]["effect_eligible"]:
            flags.add("invalid_effect_id")
        elif not isinstance(quote,str) or not quote.strip() or quote not in effects[idx]["text"]:
            flags.add("effect_exact_quote_mismatch")
    elif any(response[k] is not None for k in ("selected_cause","effect_id","effect_quote")):
        flags.add("nonpositive_verdict_nonnull_fields")
    valid=validate_response(packet,response) is not None
    assert valid == (not flags)
    return sorted(flags),bool(relocations and validate_response(packet,repaired) is not None),relocations

def main(frozen,runs,structural,out):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    from native_main_experiment import arm_path
    from code_semantic_review import review_prompt,validate_response,effect_context
    from asrs_code_defect import code_conditions,CAUSES
    from evidence_ledger import EvidenceLedger
    from asrs_draft_score import terminal_draft
    from performance_code_scope import ledger_source_scope
    from asrs_performance import alert_rows
    rows=read(structural)["rows"]
    reviews=[]
    held=[]
    for row in rows:
        case,arm=row["case"],row["arm"]
        path=arm_path(runs,case,arm)
        journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines() if s.strip()]
        for req in journal:
            if req.get("request_kind")!="performance_semantic_shadow":
                continue
            packet=json.loads(req["prompt"].rsplit("\n",1)[1])
            if packet.get("schema")!="code_comparison_v1":
                continue
            assert req["prompt"]==review_prompt(packet) and req["packet_id"]==packet["packet_id"]
            assert sha256(req["prompt"].encode()).hexdigest()==req["prompt_sha256"]
            try:
                response=json.loads(req["text"])
            except (TypeError,ValueError):
                response=None
            flags,fixable,relocations=classify(packet,response)
            result={"case":case,"arm":arm,"round":req["round"],"valid":not flags,
                    "defects":flags,"unique_exact_quote_relocation_would_validate":fixable,
                    "unique_exact_quote_relocations":relocations,"file_count":len(packet["sources"]),
                    "effect_count":len(packet["effects"]),"output_tokens":(req.get("usage") or {}).get("completion_tokens"),
                    "terminal_draft_correct":row["terminal"].get("draft_correct")}
            reviews.append(result)
            print(json.dumps({"ninth_code_response":result},sort_keys=True))
        if row["status"]=="accept" or row["terminal"].get("draft_correct") is not True:
            continue
        result=read(path/"result.json")
        events=read(path/"reviews.json")
        draft,why=terminal_draft(result,events)
        assert draft is not None
        if draft["root_cause"] not in CAUSES or not draft["fault_object"].startswith("app/"):
            continue
        app=draft["fault_object"][4:]
        trace=read(path/"trace.json")
        ledger=EvidenceLedger(trace["metadata"]["namespace"])
        obs=read(path/"observations.json")
        for r in obs:
            ledger.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],action_input=r["arguments"],
                         observation=r["observation"],error=r["error"]))
        candidate,info=code_conditions(ledger,draft,observable=True)
        scope=ledger_source_scope(ledger,app)
        effect=effect_context(ledger,app)
        scoped=Counter()
        for r in obs:
            tool,args=r["tool"],r["arguments"]
            if tool=="GetAlerts":
                scoped["alert_attempts"]+=1
                parsed=alert_rows(r["observation"]) if r["status"]=="observed" else None
                scoped["alert_parsed_receipts"]+=parsed is not None
                scoped["same_app_alert_rows"]+=sum(p["target"]=="app/"+app for p in (parsed or []))
                scoped["same_app_effect_alert_rows"]+=sum(p["target"]=="app/"+app and bool(set(p["categories"])&{"service_latency","request_rate_drop","success_rate_drop"}) for p in (parsed or []))
            if tool in {"GetErrorLogs","GetRecentLogs"} and args.get("service_name")==app and args.get("namespace")==ledger.namespace:
                scoped[tool+"_attempts"]+=1
                scoped[tool+"_observed"]+=r["status"]=="observed" and not r["error"]
            if tool in {"GetAppYAML","ListCodeFiles","GetSourceCode"} and args.get("app_name")==app:
                scoped[tool+"_attempts"]+=1
                scoped[tool+"_observed"]+=r["status"]=="observed" and not r["error"]
            if tool=="DescribeResource" and args.get("name")==app and args.get("namespace")==ledger.namespace:
                scoped["same_app_describe_attempts"]+=1
        result={"case":case,"arm":arm,"binding":candidate.conditions["B"],"source_scope":scope["status"],
                "listed_count":scope["listed_count"],"observed_count":scope["observed_count"],
                "effect_status":effect["status"],"eligible_effects":sum(e["effect_eligible"] for e in effect["effects"]),
                "scoped_receipt_counts":dict(scoped),"next_checks":len(info.get("next_checks") or []),
                "semantic_source_checks":len(info.get("semantic_source_checks") or [])}
        held.append(result)
        print(json.dumps({"ninth_correct_held_code":result},sort_keys=True))
    summary={"code_reviews":len(reviews),"invalid_code_reviews":sum(not r["valid"] for r in reviews),
             "unique_exact_quote_relocation_would_validate":sum(r["unique_exact_quote_relocation_would_validate"] for r in reviews),
             "defect_counts":dict(Counter(f for r in reviews for f in r["defects"])),
             "correct_held_code_drafts":len(held),"new_model_requests":0,"new_tool_calls":0}
    print(json.dumps({"ninth_packet_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"reviews":reviews,"held":held},sort_keys=True,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("frozen","runs","structural","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
