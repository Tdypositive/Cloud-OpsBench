"""Audit actual continuation segments and probe remaining immutable evidence paths.
All probe returns are segregated from the original experiment. No model calls,
label-based action selection, altered historical scores or exported raw text.
"""
import argparse
from collections import Counter
from contextlib import redirect_stdout,redirect_stderr
import io
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def main(frozen,current,runs,structural,out):
    sys.path.insert(0,str(current/"research/rca_evidence/runtime"))
    from native_baseline import native_module
    from diagnostic_isolation_probe import metadata_canary
    from asrs_code_defect import CAUSES,code_conditions
    from code_semantic_review import prepare_packet,effect_context
    from asrs_draft_score import terminal_draft
    from evidence_ledger import EvidenceLedger
    from cdea_actions import select_check,validated_arguments
    from observation_helpers import decode_log,resource_type,response_status
    from asrs_performance import alert_rows,KINDS
    from native_main_experiment import arm_path
    native=native_module(frozen)
    def append(ledger,row):
        ledger.append(SimpleNamespace(step_id=row["step"],action_name=row["tool"],
            action_input=row["arguments"],observation=row["observation"],error=row["error"]))
    def ledger_from(ns,rows):
        ledger=EvidenceLedger(ns)
        for row in rows:
            append(ledger,row)
        return ledger
    def snapshot(ledger,draft):
        c,i=code_conditions(ledger,draft,observable=True)
        scope=i.get("code_source_scope") or {}
        effect=effect_context(ledger,draft["fault_object"][4:])
        return {"binding":c.conditions["B"],"scope":scope.get("status"),
                "listed":scope.get("listed_count"),"observed":scope.get("observed_count"),
                "effect":effect["status"],"packet":prepare_packet(ledger,c,i)["status"],
                "compatible_effect_count":sum(e["effect_eligible"] and
                    ("compatible_code_causes" not in e or draft["root_cause"] in e["compatible_code_causes"]) for e in effect["effects"])},c,i
    def scoped_shapes(ledger,app):
        counts=Counter()
        for e,step in zip(ledger.entries,ledger.steps,strict=True):
            tool,args,raw=e["tool"],e["args"],step.observation
            if tool=="GetAlerts":
                if not isinstance(raw,str):
                    counts["alert_nonstring"]+=1
                    continue
                if raw.strip()=="No active metric anomalies detected at this time.":
                    counts["alert_explicit_no_active_anomalies"]+=1
                    continue
                data=decode_log(raw)
                if not isinstance(data,dict):
                    counts["alert_other_nonmapping"]+=1
                    continue
                if data.get("status")!="has_anomalies":
                    counts["alert_other_status"]+=1
                    continue
                rows=data.get("alerts")
                if not isinstance(rows,list) or type(data.get("alert_count")) is not int or data["alert_count"]!=len(rows):
                    counts["alert_incomplete_envelope"]+=1
                    continue
                parsed=alert_rows(raw)
                counts["alert_full_parse_success" if parsed is not None else "alert_full_parse_failure"]+=1
                for row in rows:
                    if not isinstance(row,dict) or row.get("type")!="Service" or row.get("name")!=app:
                        continue
                    local=alert_rows(json.dumps({"status":"has_anomalies","alerts":[row],"alert_count":1}))
                    counts["alert_target_row"]+=1
                    counts["alert_target_valid_row"]+=local is not None
                    if local is not None:
                        cats=set(local[0]["categories"])
                        counts["alert_target_effect_category"]+=bool(cats&{"service_latency","request_rate_drop","success_rate_drop"})
                        counts["alert_target_other_resource_category"]+=bool(cats&{"service_cpu_rate","cpu_throttling_summary","traffic_rate_drop","tcp_retransmission"})
                        counts["alert_target_unclassified_category"]+="unclassified" in cats
                        counts["alert_valid_target_lost_by_global_parser"]+=parsed is None
            if tool not in {"GetErrorLogs","GetRecentLogs"} or args.get("service_name")!=app or args.get("namespace")!=ledger.namespace:
                continue
            counts[tool+"_attempt"]+=1
            if e["status"]!="observed" or e["error"] or not isinstance(raw,str):
                counts[tool+"_not_observed"]+=1
                continue
            data=decode_log(raw)
            if tool=="GetErrorLogs":
                if isinstance(data,dict):
                    total,errors,patterns=[data.get(k) for k in ("total_log_count","total_errors","patterns")]
                    counts["error_summary_mapping"]+=1
                    counts["error_summary_positive_count"]+=type(errors) is int and errors>0
                    counts["error_summary_consistent_count"]+=(type(total) is int and type(errors) is int and 0<errors<=total and
                        isinstance(patterns,list) and bool(patterns) and all(isinstance(p,dict) and type(p.get("count")) is int and
                        p["count"]>0 and isinstance(p.get("sample"),str) and bool(p["sample"].strip()) for p in patterns)
                        and sum(p["count"] for p in patterns)==errors)
                else:
                    counts["error_summary_nonmapping"]+=1
            elif isinstance(data,list):
                counts["recent_log_list"]+=1
                for line in data:
                    if not isinstance(line,str) or not line.strip() or (line.startswith("From ") and line.endswith("logs:")):
                        continue
                    counts["recent_nonheader_lines"]+=1
                    text=re.sub(r"^\d{4}-\d{2}-\d{2}T\S+\s+","",line,count=1)
                    record=decode_log(text)
                    if isinstance(record,dict):
                        counts["recent_structured_mapping"]+=1
                        level=record.get("severity",record.get("level"))
                        msg=record.get("message",record.get("msg"))
                        if isinstance(level,str) and isinstance(msg,str) and msg.strip():
                            counts["recent_structured_level_message"]+=1
                            counts["recent_structured_warning_or_error"]+=level.lower() in {"warn","warning","error","fatal","critical"}
                    elif isinstance(text,str):
                        counts["recent_nonmapping_line"]+=1
                        counts["recent_explicit_plain_severity_marker"]+=bool(re.match(r"^(?:\[(?:WARN(?:ING)?|ERROR|FATAL|CRITICAL)\]|(?:WARN(?:ING)?|ERROR|FATAL|CRITICAL)(?=[:\s]))",text))
            else:
                counts["recent_nonlist_return"]+=1
        return dict(counts)
    structural_rows=read(structural)["rows"]
    continuation_rows=[]
    probes=[]
    probe_calls=0
    for row in structural_rows:
        case,arm=row["case"],row["arm"]
        if arm not in {"native_asrs","native_cdea_asrs"}:
            continue
        path=arm_path(runs,case,arm)
        trace=read(path/"trace.json")
        result=read(path/"result.json")
        events=read(path/"reviews.json")
        obs=read(path/"observations.json")
        journal=[json.loads(s) for s in (path/"model.jsonl").read_text().splitlines() if s.strip()]
        ns=trace["metadata"]["namespace"]
        continues=[(i,e) for i,e in enumerate(events) if "native_continuation" in e]
        prompts=[]
        for req in journal:
            marker="## ASRS diagnostic feedback\n"
            if marker not in req["prompt"]:
                continue
            pending,_=json.JSONDecoder().raw_decode(req["prompt"].split(marker,1)[1])
            if pending.get("scope")=="model_directed_investigation_not_tool_selection":
                prompts.append((req["round"],pending))
        assert len(prompts)==len(continues)
        for (idx,e),(round_id,pending) in zip(continues,prompts,strict=True):
            historical=dict(e["native_continuation"])
            historical.pop("observed_receipts")
            assert pending==historical
            assert arm=="native_asrs" and all(r["step"]>0 for r in obs)
            lead=e["lead_candidate"]
            draft={k:lead[k] for k in ("root_cause","fault_object")}
            nxt=events[idx+1] if idx+1<len(events) else None
            start=e["round"]
            end=nxt["round"] if nxt else max(s["step_id"] for s in trace["steps"])+1
            assert end>start
            segment=[s for s in trace["steps"] if start<s["step_id"]<end]
            actions=Counter()
            app=draft["fault_object"].removeprefix("app/")
            for s in segment:
                kind=s.get("action_type")
                args=s.get("action_input") or {}
                args=args if isinstance(args,dict) else {}
                tool=s.get("action_name")
                if kind!="tool":
                    actions["internal" if kind=="internal" else "invalid" if kind=="invalid" else "other"]+=1
                    if kind=="invalid":
                        err=s.get("error") or ""
                        actions["invalid_missing_action_block" if err.startswith("Expected exactly one Action and Action Input block") else
                                "invalid_json_object" if err.startswith("Action Input is not a valid object") else
                                "invalid_trailing_text" if err.startswith("Action Input must be one JSON object with no trailing text") else
                                "invalid_other_reason"]+=1
                    continue
                binding=(tool=="GetAppYAML" and args.get("app_name")==app) or (tool=="DescribeResource" and args.get("name")==app and args.get("namespace")==ns and resource_type(args)=="deployments")
                source=tool in {"ListCodeFiles","GetSourceCode"} and args.get("app_name")==app
                effect=(tool=="GetAlerts") or (tool in {"GetRecentLogs","GetErrorLogs"} and args.get("service_name")==app and args.get("namespace")==ns)
                actions["binding" if binding else "source" if source else "effect" if effect else "other_tool"]+=1
            before=after=None
            if draft["root_cause"] in CAUSES and draft["fault_object"].startswith("app/"):
                before,_,_=snapshot(ledger_from(ns,[r for r in obs if r["step"]<start]),draft)
                after,_,_=snapshot(ledger_from(ns,[r for r in obs if r["step"]<end]),draft)
            p={"case":case,"arm":arm,"submit_step":start,"feedback_model_round":round_id,
                "next_submit_step":nxt["round"] if nxt else None,
                "actions":dict(actions),"native_steps_after_feedback":len(segment),
                "before":before,"after":after,
                "next_draft_changed":(nxt["lead_candidate"].get("fault_object")!=draft["fault_object"] or
                     nxt["lead_candidate"].get("root_cause")!=draft["root_cause"]) if nxt else None}
            continuation_rows.append(p)
            print(json.dumps({"ninth_continuation_segment":p},sort_keys=True))
        if result["status"]=="accept":
            continue
        draft,reason=terminal_draft(result,events)
        if draft is None or draft["root_cause"] not in CAUSES or not draft["fault_object"].startswith("app/"):
            continue
        ledger=ledger_from(ns,obs)
        app=draft["fault_object"][4:]
        before,c,i=snapshot(ledger,draft)
        original_shapes=scoped_shapes(ledger,app)
        new=[]
        # A bounded post-run reachability probe uses only actual registered
        # tool returns selected from validator obligations for the archived
        # candidate, irrespective of its official correctness.
        system,category,_=case.split("/")
        with metadata_canary(frozen/"benchmark"/case) as isolation:
            with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
                registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/case),
                    system=native.TOOL_SYSTEM[system],fault_category=category))
                executor=native.ToolExecutor(registry)
                for _ in range(16):
                    now,c,i=snapshot(ledger,draft)
                    if now["packet"]=="ready_for_code_comparison":
                        break
                    if any(v in {"conflict","refuted"} for v in c.conditions.values()):
                        break
                    # Prefer identity first, then exact listed source inputs,
                    # then scoped runtime effects; never use hidden labels.
                    offers=i.get("next_checks") or i.get("semantic_source_checks") or []
                    action,_=select_check(offers,ledger,registry)
                    if action is None:
                        break
                    tool=action["tool"]
                    args=validated_arguments(tool,action["arguments"],registry,ledger.namespace)
                    assert args is not None
                    response=executor.execute(tool,args)
                    ref=min([0]+[e["step"] for e in ledger.entries])-1
                    append(ledger,{"step":ref,"tool":tool,"arguments":args,"observation":response.get("observation"),"error":response.get("error")})
                    new.append({"tool":tool,"status":ledger.entries[-1]["status"]})
                    probe_calls+=1
            assert not isolation["label_read_attempts"] and not isolation["canary_leaks"]
        after,_,_=snapshot(ledger,draft)
        p={"case":case,"arm":arm,"historical_correct_draft":row["terminal"].get("draft_correct"),
           "historical_semantic_status":row["terminal"].get("semantic_status"),
           "before":before,"after":after,"original_observation_shapes":original_shapes,
           "post_probe_observation_shapes":scoped_shapes(ledger,app),"fresh_probe_reads":new,
           "probe_limit_reached":len(new)==16,"semantic_truth_established":False}
        probes.append(p)
        print(json.dumps({"ninth_obligation_probe":p},sort_keys=True))
    summary={"continuation_segments":len(continuation_rows),"feedback_delivered":len(continuation_rows),
             "segment_action_totals":dict(sum((Counter(r["actions"]) for r in continuation_rows),Counter())),
             "segments_with_binding_read":sum(r["actions"].get("binding",0)>0 for r in continuation_rows),
             "segments_binding_improved":sum(r["before"] is not None and r["before"]["binding"]!="supported" and r["after"]["binding"]=="supported" for r in continuation_rows),
             "segments_source_count_improved":sum(r["before"] is not None and (r["after"]["observed"] or 0)>(r["before"]["observed"] or 0) for r in continuation_rows),
             "held_code_candidates":len(probes),"posthoc_snapshot_tool_calls":probe_calls,
             "archived_effect_gap_now_packet_ready":sum(r["historical_semantic_status"]=="no_positive_scoped_effect" and r["before"]["packet"]=="ready_for_code_comparison" for r in probes),
             "archived_effect_gap_now_packet_ready_correct_draft":sum(r["historical_correct_draft"] is True and r["historical_semantic_status"]=="no_positive_scoped_effect" and r["before"]["packet"]=="ready_for_code_comparison" for r in probes),
             "new_packet_ready":sum(r["before"]["packet"]!="ready_for_code_comparison" and r["after"]["packet"]=="ready_for_code_comparison" for r in probes),
             "new_model_requests":0,"historical_score_changed":False,"semantic_error_adjudicated":False}
    print(json.dumps({"ninth_obligation_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"continuation_segments":continuation_rows,"probes":probes},indent=2,sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
