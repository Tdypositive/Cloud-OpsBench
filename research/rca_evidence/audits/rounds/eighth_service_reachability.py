"""Offline test of the proposed Service evidence discovery path.

Use actual archived terminal drafts and receipts only as retrospective inputs.
New reads are through the unchanged native snapshot executor. No live
cluster, model, label lookup, synthetic submission or change to official
scores. Follow only a uniquely admitted lead check; stop on ambiguity.
"""
import argparse
from collections import Counter
from importlib.util import spec_from_file_location,module_from_spec
import json
from pathlib import Path
import sys
from unittest.mock import patch


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(frozen,runs):
    sys.path.insert(0,str(frozen/"research/rca_evidence/runtime"))
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from adapters import engine
    from native_baseline import native_module
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from cdea_actions import select_check,validated_arguments
    from observation_helpers import action_key
    from runtime.core import StepRecord
    spec=spec_from_file_location("proposed_service_validator",(Path(__file__).resolve().parents[2] / "runtime/stopping/asrs_workload.py"))
    updated=module_from_spec(spec)
    spec.loader.exec_module(updated)
    totals=Counter()
    with engine(frozen) as runtime:
        native=native_module(frozen)
        rules=runtime.component.load_rules()
        with patch("asrs_snapshot.service_conditions",updated.service_conditions):
            for assignment in read(runs/"plan.json")["assignments"]:
                case=assignment["case"]
                system,category,_=case.split("/")
                for arm in ("native_asrs","native_cdea_asrs"):
                    path=runs/case/arm
                    result=read(path/"result.json")
                    if result["status"]!="abstain":
                        continue
                    events=read(path/"reviews.json")
                    draft=events[-1].get("draft") or {}
                    proposals=draft.get("top_3_predictions",[])
                    if not proposals or proposals[0]["root_cause"] not in updated.SERVICE_CAUSES:
                        continue
                    trace=read(path/"trace.json")
                    ledger=EvidenceLedger(trace["metadata"]["namespace"])
                    for row,entry in zip(read(path/"observations.json"),read(path/"ledger.json"),strict=True):
                        ledger.append(StepRecord(step_id=row["step"],prompt="",raw_model_output="",
                            action_type="tool",action_name=row["tool"],action_input=row["arguments"],
                            observation=row["observation"],error=row["error"]))
                        assert ledger.entries[-1]==entry
                    registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/case),
                        system=native.TOOL_SYSTEM[system],fault_category=category))
                    executor=native.ToolExecutor(registry)
                    lead=proposals[0]["root_cause"]+"@"+proposals[0]["fault_object"]
                    def assess():
                        evaluated=evaluate_snapshot_candidates(ledger,proposals,runtime.component,rules,observable=True)
                        return next((c,i) for c,i in evaluated if c.identity==lead)
                    candidate,info=assess()
                    before=dict(candidate.conditions)
                    changes=[]
                    reason="bounded_audit_limit"
                    # The bound is for this audit only, never an algorithm or
                    # live diagnostic budget. Do not synthesize observations.
                    for _ in range(12):
                        if all(candidate.conditions[k]=="supported" for k in "BML"):
                            reason="local_conditions_supported"
                            break
                        if any(v in {"conflict","refuted"} for v in candidate.conditions.values()):
                            reason="refutation_or_conflict"
                            break
                        offers=info.get("next_checks") or info.get("graded_binding_next_checks") or []
                        admitted={}
                        prior={action_key(e["tool"],validated_arguments(e["tool"],e["args"],registry,ledger.namespace))
                               for e in ledger.entries if validated_arguments(e["tool"],e["args"],registry,ledger.namespace) is not None}
                        for offer in offers:
                            _,allowed=select_check([offer],ledger,registry)
                            for wire in allowed:
                                args=validated_arguments(wire["tool"],wire["arguments"],registry,ledger.namespace)
                                if args is not None and action_key(wire["tool"],args) not in prior:
                                    admitted[action_key(wire["tool"],args)]=(wire["tool"],args)
                        if len(admitted)!=1:
                            reason="no_unique_fresh_admitted_read"
                            break
                        tool,args=next(iter(admitted.values()))
                        response=executor.execute(tool,args)
                        ref=min([0]+[e["step"] for e in ledger.entries])-1
                        ledger.append(StepRecord(step_id=ref,prompt="",raw_model_output="",action_type="tool",
                            action_name=tool,action_input=args,observation=response.get("observation"),error=response.get("error")))
                        candidate,info=assess()
                        changes.append({"tool":tool,"observed":ledger.entries[-1]["status"]=="observed",
                                        "conditions":dict(candidate.conditions)})
                    totals["archived_service_abstentions"]+=1
                    totals["offline_snapshot_reads"]+=len(changes)
                    totals["local_conditions_supported"]+=int(all(candidate.conditions[k]=="supported" for k in "BML"))
                    print(json.dumps({"service_reachability_row":{"case":case,"arm":arm,"initial":before,
                          "reads":changes,"final":dict(candidate.conditions),"termination":reason,
                          "new_model_requests":0,"acceptance_not_tested":True}}))
    print(json.dumps({"service_reachability_audit":dict(totals),"scope":"retrospective_native_snapshot_read_reachability_not_diagnosis",
                      "new_model_requests":0,"label_reads":0}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    a=p.parse_args()
    audit(a.frozen.resolve(),a.runs.resolve())
