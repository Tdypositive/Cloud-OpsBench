"""Run actual CDEA ranking/dispatch from a frozen observed prefix.

Selection is observation-only across every archived treatment trace, never
conditioned on truth, draft correctness, case name or failure label. The
historical prefix is not modified. Subsequent probes are separate, bounded
post-hoc native tool reads and not claimed to reproduce model behavior.
"""
import argparse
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
    from adapters import engine
    from native_baseline import native_module
    from native_treatment import ChargedNativeTools
    from native_cdea_acquisition import NativeCDEA
    from diagnostic_isolation_probe import metadata_canary
    from native_main_experiment import arm_path
    from evidence_ledger import EvidenceLedger
    from asrs_code_defect import oom_source_inquiries
    from performance_code_scope import ledger_source_scope
    from advisor_plan import admit_read_batch
    rows=[]
    with engine(frozen) as runtime:
        native=native_module(frozen)
        rules=runtime.component.load_rules()
        for item in read(structural)["rows"]:
            if item["arm"]=="native_baseline":
                continue
            path=arm_path(runs,item["case"],item["arm"])
            ns=read(path/"trace.json")["metadata"]["namespace"]
            ledger=EvidenceLedger(ns)
            obs=read(path/"observations.json")
            system,category,_=item["case"].split("/")
            found=None
            calls=[]
            scopes=[]
            with metadata_canary(frozen/"benchmark"/item["case"]) as guard:
                with redirect_stdout(io.StringIO()),redirect_stderr(io.StringIO()):
                    registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/item["case"]),
                        system=native.TOOL_SYSTEM[system],fault_category=category))
                    for r in obs:
                        ledger.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],action_input=r["arguments"],
                            observation=r["observation"],error=r["error"]))
                        if r["step"]<=0:
                            continue
                        batches=oom_source_inquiries(ledger)
                        valid=[offers for offers in batches if (lambda a:bool(a[0]) and not a[1])(admit_read_batch(offers,ledger,registry))]
                        if valid:
                            found=r["step"]
                            break
                    if found is not None:
                        apps=sorted({o["arguments"]["app_name"] for batch in valid for o in batch})
                        tools=ChargedNativeTools(native.ToolExecutor(registry),6)
                        acq=NativeCDEA(ledger,tools,registry,runtime.component,rules)
                        result=acq.advance(20)
                        # Further probes deliberately exercise the existing
                        # recovery entry with a controlled warning. This
                        # does NOT assert that a real Agent stalls here.
                        for k in range(5):
                            if not result or tools.remaining<=0:
                                break
                            result=acq.recover("extended_investigation_without_new_evidence",19-k)
                        for rec in acq.records:
                            r=rec.get("read")
                            receipt=(r or {}).get("receipt",{})
                            calls.append({"status":rec["status"],"scope":rec.get("acquisition_scope"),
                                "tool":(r or {}).get("action",{}).get("tool"),
                                "receipt_status":receipt.get("status"),"trigger":rec.get("trigger","new_native_receipt")})
                        assert tools.calls==sum(c["status"]=="read" for c in calls)
                        assert tools.calls<=6
                        for app in apps:
                            scope=ledger_source_scope(ledger,app)
                            scopes.append({k:scope[k] for k in ("status","listed_count","observed_count")})
                assert not guard["label_read_attempts"] and not guard["canary_leaks"] and not guard["prompt_requests"]
            row={"case":item["case"],"arm":item["arm"],"first_admitted_native_prefix":found,
                 "dispatches":calls,"source_scopes":scopes}
            rows.append(row)
            print(json.dumps({"tenth_cdea_dispatch":row},sort_keys=True))
    summary={"treatment_traces":len(rows),"eligible_prefixes":sum(r["first_admitted_native_prefix"] is not None for r in rows),
             "first_action_source_listing":sum(bool(r["dispatches"] and r["dispatches"][0]["tool"]=="ListCodeFiles") for r in rows),
             "complete_displayed_source_scopes":sum(s["status"]=="all_listed_sources_observed" for r in rows for s in r["source_scopes"]),
             "posthoc_tool_calls":sum(c["status"]=="read" for r in rows for c in r["dispatches"]),
             "controlled_stall_recovery":True,"historical_score_changed":False,"new_model_requests":0}
    print(json.dumps({"tenth_cdea_dispatch_summary":summary},sort_keys=True))
    out.write_text(json.dumps({"summary":summary,"rows":rows},indent=2,sort_keys=True))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    for n in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+n,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
