"""Audit post-run readiness for new source-only and uncertainty paths, without LLM."""
import argparse
from collections import Counter
from contextlib import redirect_stdout,redirect_stderr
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
    from diagnostic_isolation_probe import metadata_canary,verify_isolation
    from native_main_experiment import arm_path
    from asrs_draft_score import terminal_draft
    from evidence_ledger import EvidenceLedger
    from asrs_code_defect import CAUSES,code_conditions
    from code_semantic_review import prepare_packet as code_packet
    from asrs_performance import performance_conditions
    from performance_semantic_review import prepare_packet as perf_packet
    from native_stop_recovery import semantic_recovery_checks,reachability
    from advisor_plan import admit_read_batch
    from cdea_actions import validated_arguments
    native=native_module(frozen)
    source_rows=[]
    recovery_rows=[]
    for row in read(structural)["rows"]:
        if row["arm"] not in {"native_asrs","native_cdea_asrs"} or row["status"]=="accept":
            continue
        path=arm_path(runs,row["case"],row["arm"])
        result=read(path/"result.json")
        events=read(path/"reviews.json")
        draft,_=terminal_draft(result,events)
        if not draft:
            continue
        trace=read(path/"trace.json")
        raw=read(path/"observations.json")
        def build():
            l=EvidenceLedger(trace["metadata"]["namespace"])
            for r in raw:
                l.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],action_input=r["arguments"],observation=r["observation"],error=r["error"]))
            return l
        ledger=build()
        if draft["root_cause"] in CAUSES:
            c,i=code_conditions(ledger,draft,observable=True)
            standard=code_packet(ledger,c,i)
            alternate=code_packet(ledger,c,i,source_only=True)
            item={"case":row["case"],"arm":row["arm"],"standard_status":standard["status"],
                  "source_only_status":alternate["status"],"correct_historical_draft":row["terminal"].get("draft_correct"),
                  "source_count":len(alternate["packet"]["sources"]) if alternate["packet"] else 0}
            source_rows.append(item)
            print(json.dumps({"ninth_source_only_readiness":item},sort_keys=True))
        if draft["root_cause"]!="pod_cpu_overload":
            continue
        review=events[-1].get("performance_semantic_shadow")
        c,i=performance_conditions(ledger,draft,observable=True)
        offers=semantic_recovery_checks(ledger,c,i,review)
        if not offers:
            continue
        _,category,_=row["case"].split("/")
        reads=[]
        with metadata_canary(frozen/"benchmark"/row["case"]) as guard:
            with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
                registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/row["case"]),
                    system="boutique",fault_category=category))
                executor=native.ToolExecutor(registry)
                admitted,rejected=admit_read_batch(offers,ledger,registry)
                report=reachability([(c,dict(i,semantic_recovery_checks=offers))],c.identity,ledger,registry,
                    events[-1]["asrs_decision"],remaining_tools=200-result["tools"])
                old=perf_packet(ledger,c,i)["packet"]
                for check,_ in admitted.values():
                    fresh=build()
                    args=validated_arguments(check.tool,check.arguments,registry,fresh.namespace)
                    assert args is not None
                    result_read=executor.execute(check.tool,args)
                    ref=min([0]+[e["step"] for e in fresh.entries])-1
                    fresh.append(SimpleNamespace(step_id=ref,action_name=check.tool,action_input=args,
                        observation=result_read.get("observation"),error=result_read.get("error")))
                    fc,fi=performance_conditions(fresh,draft,observable=True)
                    new=perf_packet(fresh,fc,fi)["packet"]
                    reads.append({"tool":check.tool,"status":fresh.entries[-1]["status"],
                                  "changes_packet":bool(new and new["packet_id"]!=old["packet_id"])})
            assert not guard['label_read_attempts'] and not guard['canary_leaks'] and not guard['prompt_requests']
        item={"case":row["case"],"arm":row["arm"],"reachability":report["state"],
              "admitted_context_reads":reads,"historical_score_changed":False}
        recovery_rows.append(item)
        print(json.dumps({"ninth_semantic_recovery":item},sort_keys=True))
    summary={"source_only_ready":sum(r["source_only_status"]=="ready_for_source_hypothesis" for r in source_rows),
             "undetermined_recovery_cases":len(recovery_rows),
             "posthoc_context_reads":sum(len(r["admitted_context_reads"]) for r in recovery_rows),
             "changed_packets":sum(a["changes_packet"] for r in recovery_rows for a in r["admitted_context_reads"]),
             "new_model_requests":0,"historical_score_changed":False}
    print(json.dumps({"ninth_semantic_recovery_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"source_only":source_rows,"recovery":recovery_rows},indent=2,sort_keys=True))
if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
