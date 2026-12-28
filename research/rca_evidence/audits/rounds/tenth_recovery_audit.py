"""Replay held and prematurely accepted application drafts with current recovery paths.
The original frozen scores are reproduced separately. No model calls or diagnostic
use of evaluator labels; all new snapshot receipts are post-hoc and not historical.
"""
import argparse
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace

def read(p):
    return json.loads(p.read_text(encoding="utf-8"))

def main(frozen,current,runs,structural,out):
    sys.path.insert(0,str(current/"research/rca_evidence/runtime"))
    from native_baseline import native_module
    from diagnostic_isolation_probe import metadata_canary
    from native_main_experiment import arm_path
    from evidence_ledger import EvidenceLedger
    from asrs_code_defect import CAUSES,app_pod_context,oom_source_inquiries,code_conditions
    from asrs_snapshot import evaluate_snapshot_candidates
    from native_stop_recovery import continuation,reachability
    from native_semantic_acquisition import semantic_input_choices
    from code_semantic_review import prepare_packet
    from advisor_plan import admit_read_batch
    from cdea_actions import validated_arguments
    native=native_module(frozen)
    results=[]
    probe_reads=0
    for row in read(structural)["rows"]:
        if row["arm"]=="native_baseline":
            continue
        path=arm_path(runs,row["case"],row["arm"])
        result=read(path/"result.json")
        events=read(path/"reviews.json")
        lead=(events[-1].get("lead_candidate") if events else
              next(iter(result.get("predictions",[])),None))
        if not lead or not lead["fault_object"].startswith("app/"):
            continue
        draft={k:lead[k] for k in ("root_cause","fault_object")}
        proposed=draft["root_cause"]+"@"+draft["fault_object"]
        app=draft["fault_object"][4:]
        trace=read(path/"trace.json")
        obs=read(path/"observations.json")
        ledger=EvidenceLedger(trace["metadata"]["namespace"])
        _,category,_=row["case"].split("/")
        item={"case":row["case"],"arm":row["arm"],"historical_status":row["status"],
              "historical_binding":row["terminal"].get("conditions",{}).get("B"),
              "first_admitted_oom_source_prefix":None,"first_admitted_oom_source_tool":None}
        def append(r):
            ledger.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],action_input=r["arguments"],
                observation=r["observation"],error=r["error"]))
        with metadata_canary(frozen/"benchmark"/row["case"]) as guard:
            with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
                registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/row["case"]),
                    system="boutique",fault_category=category))
                executor=native.ToolExecutor(registry)
                for r in obs:
                    append(r)
                    if item["first_admitted_oom_source_prefix"] is not None:
                        continue
                    batches=oom_source_inquiries(ledger,app)
                    selected=semantic_input_choices([],ledger,registry,200-len(ledger.entries),scoped_source_offers=batches)
                    if selected:
                        item["first_admitted_oom_source_prefix"]=r["step"]
                        item["first_admitted_oom_source_tool"]=selected[1][0].tool
                evaluated=evaluate_snapshot_candidates(ledger,[draft],None,{},observable=True)
                c,i=next((c,i) for c,i in evaluated if c.identity==proposed)
                item["new_conditions"]={k:v.value for k,v in c.conditions.items()}
                item["scoped_pod_refs"]=[r for r,_ in app_pod_context(ledger,app)[0]]
                if draft["root_cause"] in CAUSES:
                    item["code_packet_status"]=prepare_packet(ledger,c,i)["status"]
                gate=events[-1].get("asrs_decision",{}) if events else {}
                if row["status"]!="accept" and gate:
                    report=reachability(evaluated,proposed,ledger,registry,gate,remaining_tools=200-result["tools"])
                    item["current_reachability"]=report
                    offer=continuation(evaluated,proposed,ledger,registry,gate,remaining_tools=200-result["tools"],
                        remaining_models=200-result["model_calls"],previous_version=None)
                    item["fresh_recovery_available"]=offer is not None
                    if offer:
                        item["recovery_obligation_types"]=[o["condition"] for o in offer[1]["evidence_obligations"]]
                item["posthoc_source_reads"]=[]
                # Only the new OOM source-inquiry branch. No candidate labels
                # determine which app/file is read; all offers are admitted.
                if row["status"]!="accept" and draft["root_cause"]=="container_memory_limit_too_low":
                    for _ in range(8):
                        batches=oom_source_inquiries(ledger,app)
                        choices=semantic_input_choices([],ledger,registry,200-len(ledger.entries),scoped_source_offers=batches)
                        if not choices:
                            break
                        check=choices[1][0]
                        args=validated_arguments(check.tool,check.arguments,registry,ledger.namespace)
                        assert args is not None
                        response=executor.execute(check.tool,args)
                        ref=min([0]+[e["step"] for e in ledger.entries])-1
                        append({"step":ref,"tool":check.tool,"arguments":args,
                                "observation":response.get("observation"),"error":response.get("error")})
                        item["posthoc_source_reads"].append({"tool":check.tool,"status":ledger.entries[-1]["status"]})
                        probe_reads+=1
                    from performance_code_scope import ledger_source_scope
                    scope=ledger_source_scope(ledger,app)
                    item["posthoc_source_scope"]={k:scope[k] for k in ("status","listed_count","observed_count")}
            assert not guard["label_read_attempts"] and not guard["canary_leaks"] and not guard["prompt_requests"]
        results.append(item)
        print(json.dumps({"tenth_recovery_probe":item},sort_keys=True))
    summary={"audited":len(results),"fresh_recovery_available":sum(r.get("fresh_recovery_available",False) for r in results),
             "posthoc_source_reads":probe_reads,"historical_score_changed":False,"new_model_requests":0,
             "semantic_correctness_established":False}
    print(json.dumps({"tenth_recovery_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"rows":results},indent=2,sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
