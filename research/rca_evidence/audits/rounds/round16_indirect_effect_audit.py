"""Audit source-only cases for indirect effect evidence via native observations.

No label reads, no model calls, no causal credit. Select caller topology
from already observed business-request alerts; never scan unobserved cache
entries or hardcode service identities or case-specific rules.
"""
import argparse
from collections import Counter
from contextlib import redirect_stdout, redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace
from cdea_fixed_prefix_replay import verified_receipts
from round16_review_budget_probe import collect,read

def main(root,runs,out):
    items=collect(root,runs)
    from adapters import engine
    with engine(root):
        from evidence_ledger import EvidenceLedger
        from code_semantic_review import request_error_summary,effect_context
        from observation_helpers import decode_log,action_key
        from native_baseline import native_module
        from native_treatment import ChargedNativeTools
        from diagnostic_isolation_probe import metadata_canary
        from cdea_actions import validated_arguments
        from asrs_runtime_plan import execute_planned_read
        from shared_gap_loop import append_observation
        native=native_module(root)
        rows=[]
        for meta,req in items:
            if meta["packet_schema"]!="code_source_hypothesis_v1":
                continue
            packet=json.loads(req["messages"][0]["content"].rsplit("\n",1)[1])
            app=packet["app"]
            case,arm=meta["case"],meta["arm"]
            path=runs/case/arm
            entries,obs=verified_receipts(path)
            ns=read(path/"trace.json")["metadata"]["namespace"]
            ledger=EvidenceLedger(ns)
            for e,r in zip(entries,obs,strict=True):
                ledger.append(SimpleNamespace(step_id=r["step"],action_type="tool",action_name=r["tool"],
                    action_input=r["arguments"],observation=r["observation"],error=r["error"]))
                assert ledger.entries[-1]==e
            # Classify the actual scoped logs without exporting message text.
            levels=Counter()
            fields=Counter()
            shapes=Counter()
            callers=set()
            request_rows=0
            explicit_candidate_mentions=0
            for e,r in zip(entries,obs,strict=True):
                raw=decode_log(r["observation"])
                if e["tool"]=="GetAlerts" and isinstance(raw,dict):
                    for alert in raw.get("alerts",[]):
                        if isinstance(alert,dict) and request_error_summary(alert):
                            request_rows+=1
                            caller=alert["entry_service"]
                            if re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?",caller):
                                callers.add(caller)
                            if re.search(r"(?<![\w.-])"+re.escape(app)+r"(?![\w.-])",alert["raw_error"],re.I):
                                explicit_candidate_mentions+=1
                elif e["tool"]=="GetRecentLogs" and e["args"].get("service_name")==app and e["args"].get("namespace")==ns and isinstance(raw,list):
                    for line in raw:
                        if not isinstance(line,str):
                            shapes["nonstring"]+=1
                            continue
                        stripped=re.sub(r"^\d{4}-\d{2}-\d{2}T\S+\s+","",line,count=1)
                        record=decode_log(stripped)
                        if isinstance(record,dict):
                            shapes["structured"]+=1
                            fields.update(record.keys())
                            level=record.get("severity",record.get("level"))
                            levels[str(level).lower() if isinstance(level,str) and str(level).lower() in {"debug","info","warn","warning","error","fatal","critical","trace"} else "other_or_missing"]+=1
                        else:
                            shapes["unstructured"]+=1
            system,category,_=case.split("/")
            probes=[]
            with metadata_canary(root/"benchmark"/case) as guard:
                registry=native.build_tool_registry(native.create_k8s_tools(str(root/"benchmark"/case),system=native.TOOL_SYSTEM[system],fault_category=category))
                # Exact lead or observed failing entry service only. A static
                # dependency is context, never proof of actual request linkage.
                actions=[("GetServiceDependencies",{"service_name":name}) for name in sorted(callers|{app})]
                actions += [("GetErrorLogs",{"namespace":ns,"service_name":name}) for name in sorted(callers-{app})]
                actions += [("GetRecentLogs",{"namespace":ns,"service_name":name}) for name in sorted(callers-{app})]
                for tool,args in actions:
                    if action_key(tool,args) in ledger.attempted:
                        probes.append({"tool":tool,"scope":"candidate" if args["service_name"]==app else "observed_entry_service","status":"already_attempted"})
                        continue
                    admitted=validated_arguments(tool,args,registry,ns)
                    if admitted is None:
                        probes.append({"tool":tool,"status":"not_admitted"})
                        continue
                    fork=deepcopy(ledger)
                    tools=ChargedNativeTools(native.ToolExecutor(registry),1)
                    with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
                        receipt=execute_planned_read(fork,tools,{"tool":tool,"arguments":admitted},append=append_observation)
                    assert ledger.entries==entries and tools.calls<=1
                    fresh=fork.entries[-1] if len(fork.entries)>len(entries) else None
                    raw=decode_log(fork.raw(fresh["step"])) if fresh else None
                    # A literal name mention is a cue for investigation, not
                    # a verified edge, exception or causal attribution.
                    mentions=bool(fresh and isinstance(fork.raw(fresh["step"]),str) and re.search(r"(?<![\w.-])"+re.escape(app)+r"(?![\w.-])",fork.raw(fresh["step"]),re.I))
                    probes.append({"tool":tool,"scope":"candidate" if args["service_name"]==app else "observed_entry_service",
                        "status":receipt["status"],"receipt_status":fresh["status"] if fresh else None,
                        "decoded_type":type(raw).__name__,"candidate_name_mentioned":mentions,
                        "charged_snapshot_reads":tools.calls,"effect_context_after":effect_context(fork,app)["status"]})
                assert guard["label_read_attempts"]==guard["canary_leaks"]==guard["prompt_requests"]==0
            row={"case":case,"arm":arm,"original_effect_context":effect_context(ledger,app)["status"],
                "request_error_rows":request_rows,"request_errors_explicit_candidate_mention":explicit_candidate_mentions,
                "entry_service_count":len(callers),"scoped_log_shapes":dict(shapes),"scoped_log_fields":dict(fields),
                "scoped_log_levels":dict(levels),"probes":probes,"no_causal_credit":True}
            rows.append(row)
            print(json.dumps({"indirect_effect_audit":row},sort_keys=True),flush=True)
        assert rows
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps({"rows":rows,"new_model_requests":0,"historical_results_unchanged":True},sort_keys=True,indent=2))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("root","runs","out"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    main(a.root.resolve(),a.runs.resolve(),a.out.resolve())
