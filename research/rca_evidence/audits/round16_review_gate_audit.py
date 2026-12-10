"""Validate five recovered reviews against exact original receipts and stop gates.

No dispatch, no historical report replacement, no label access. Inspect
attempted native inputs for source-only comparisons, not hidden cache files.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from round16_review_budget_probe import collect,read,digest
from round16_review_budget_resume import check,jsonl
from round16_review_budget_execute import classify
from cdea_fixed_prefix_replay import verified_receipts
from types import SimpleNamespace

def audit(root,runs,parent,parent_export,child,child_export,out,revision):
    items=collect(root,runs)
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as tmp:
        contract=read(child/"contract.json")
        expected=check(root,runs,parent,parent_export,Path(tmp)/"continuation.json",contract["revision"])
        assert contract==expected
    assert contract["continuation_id"]=="a3a111b0c58234bfa7f997a8af87cab61e30b800e03d22d618952a39a3c41f01"
    replies=jsonl(parent/"responses.jsonl")+jsonl(child/"responses.jsonl")
    dispatch=jsonl(parent/"dispatch.jsonl")+jsonl(child/"dispatch.jsonl")
    summaries=jsonl(parent_export/"summary.jsonl")+jsonl(child_export/"summary.jsonl")
    assert len(replies)==len(dispatch)==len(summaries)==6
    from adapters import engine
    with engine(root):
        from evidence_ledger import EvidenceLedger
        from asrs_code_defect import code_conditions
        from code_semantic_review import prepare_packet,effect_context,scoped_service_alerts
        from semantic_response_normalization import normalize_code_response
        from asrs_semantic_stop import assess_semantic_stop
        from observation_helpers import decode_log
        from native_baseline import native_module
        from diagnostic_isolation_probe import metadata_canary
        from native_stop_recovery import reachability
        native=native_module(root)
        rows=[]
        for index,((meta,req),d,r,s) in enumerate(zip(items,dispatch,replies,summaries,strict=True),1):
            assert d=={"index":index,"event":"started",**meta}
            assert r["index"]==s["index"]==index and r["request"]==req
            assert all(r[k]==s[k]==v for k,v in meta.items())
            assert digest(req)==meta["request_sha256"]
            path=runs/meta["case"]/meta["arm"]
            event=read(path/"reviews.json")[-1]
            lead=event["lead_candidate"]
            original=read(path/"result.json")
            packet=json.loads(req["messages"][0]["content"].rsplit("\n",1)[1])
            classification=classify(packet,r,lead)
            assert all(s[k]==v for k,v in classification.items())
            assert s["status"]==r["status"] and s["finish_reason"]==r.get("finish_reason")
            entries,observations=verified_receipts(path)
            ns=read(path/"trace.json")["metadata"]["namespace"]
            ledger=EvidenceLedger(ns)
            for e,obs in zip(entries,observations,strict=True):
                ledger.append(SimpleNamespace(step_id=obs["step"],action_type="tool",action_name=obs["tool"],
                    action_input=obs["arguments"],observation=obs["observation"],error=obs["error"]))
                assert ledger.entries[-1]==e
            c,info=code_conditions(ledger,lead,observable=True)
            source_only=packet["schema"]=="code_source_hypothesis_v1"
            assert prepare_packet(ledger,c,info,source_only=source_only)["packet"]==packet
            gate=event["asrs_decision"]
            plan=event["runtime_plan"]
            review=normalize_code_response(packet,json.loads(r["text"])) if s["schema_valid"] else None
            assert (review is not None)==s["schema_valid"]
            qualification=assess_semantic_stop(ledger,c,info,gate,plan,review,
                draft_fresh=not event["strict_followups"],remaining_models=original["settings"]["models"]-original["model_calls"])
            app=packet["app"]
            channels=[]
            for e,obs in zip(entries,observations,strict=True):
                tool,args=e["tool"],e["args"]
                if tool=="GetAlerts" and not args:
                    scope=scoped_service_alerts(obs["observation"],app)
                    raw=decode_log(obs["observation"])
                    channels.append({"tool":tool,"status":e["status"],"scope_valid":scope is not None,
                        "local_rows":len(scope["rows"]) if scope is not None else None,
                        "global_alert_count":raw.get("alert_count") if isinstance(raw,dict) else None,
                        "unattributed_request_errors":scope["unattributed_request_error_rows"] if scope is not None else None,
                        "local_categories":sorted({k for _,p in scope["rows"] for k in p["categories"]}) if scope is not None else []})
                elif tool in {"GetErrorLogs","GetRecentLogs"} and args.get("service_name")==app and args.get("namespace")==ns:
                    raw=decode_log(obs["observation"])
                    channels.append({"tool":tool,"status":e["status"],"decoded_type":type(raw).__name__,
                        "total_errors":raw.get("total_errors") if isinstance(raw,dict) else None,
                        "row_count":len(raw) if isinstance(raw,list) else None})
            system,category,_=meta["case"].split("/")
            with metadata_canary(root/"benchmark"/meta["case"]) as guard:
                registry=native.build_tool_registry(native.create_k8s_tools(str(root/"benchmark"/meta["case"]),
                    system=native.TOOL_SYSTEM[system],fault_category=category))
                reachable=reachability([(c,info)],c.identity,ledger,registry,gate,remaining_tools=original["settings"]["tools"]-original["tools"])
            assert guard["label_read_attempts"]==guard["canary_leaks"]==guard["prompt_requests"]==0
            from asrs_source_only_stop import terminal_source_assessment
            grade=terminal_source_assessment(ledger,c,info,gate,plan,review,reachable)
            row={"terminal_evidence_assessment":grade,"index":index,"case":meta["case"],"arm":meta["arm"],"source_only":source_only,
                "status":s["status"],"schema_valid":s["schema_valid"],"local_qualification":s["qualification"],
                "full_gate":qualification,"mechanism_indications":len((review or {}).get("code_indications",[])),
                "candidate_matched_indications":sum(i["cause"]==lead["root_cause"] for i in (review or {}).get("code_indications",[])),
                "effect_context":effect_context(ledger,app)["status"],"channels":channels,
                "registered_tools":sorted(registry),"recorded_tool_counts":dict(Counter(e["tool"] for e in entries)),
                "reachability":reachable["state"],"reachability_groups":reachable["groups"],
                "native_acceptance_authorized":False}
            rows.append(row)
            print(json.dumps({"review_gate_audit":row},sort_keys=True),flush=True)
    summary={"rows":rows,"normal_review_responses":sum(x["schema_valid"] for x in rows),
        "eligible_for_next_review":sum(x["full_gate"]["decision"]=="eligible_for_experimental_review" for x in rows),
        "new_model_requests":0,"new_diagnoses":0,"original_results_unchanged":True}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(summary,sort_keys=True,indent=2))
    print(json.dumps({"review_gate_audit_summary":{k:v for k,v in summary.items() if k!="rows"}},sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("root","runs","parent","parent-export","child","child-export","out"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--revision",required=True)
    a=p.parse_args()
    audit(a.root.resolve(),a.runs.resolve(),a.parent.resolve(),a.parent_export.resolve(),
        a.child.resolve(),a.child_export.resolve(),a.out.resolve(),a.revision)
