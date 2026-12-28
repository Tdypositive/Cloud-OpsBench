"""Probe admitted unused effect channels on immutable historical ledger forks.

No new model response, causal verdict, scoring or history mutation.
Only use the actual terminal ASRS comparator and exact observed receipts.
"""
import argparse
from collections import Counter
from contextlib import redirect_stdout,redirect_stderr
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from cdea_fixed_prefix_replay import read,verified_receipts

def main(root,runs,out,round_no):
    sys.path.insert(0,str(root/"research/rca_evidence/runtime"))
    # Restore the same archived runtime modules as native_treatment.execute.
    # In particular shared_gap_loop is available only inside this engine.
    from adapters import engine
    with engine(root):
        return run_probe(root,runs,out,round_no)

def run_probe(root,runs,out,round_no):
    from native_baseline import native_module
    from diagnostic_isolation_probe import metadata_canary
    from evidence_ledger import EvidenceLedger
    from asrs_code_defect import code_conditions
    from code_semantic_review import prepare_packet,compatible_effect
    from asrs_obstacles import code_discrimination,comparison_content
    from cdea_actions import select_check,validated_arguments
    from observation_helpers import action_key
    from native_treatment import ChargedNativeTools
    from asrs_runtime_plan import execute_planned_read
    from shared_gap_loop import append_observation
    from asrs_performance import KINDS
    plan=read(runs/"plan.json")
    native=native_module(root)
    rows=[]
    for assignment in plan["assignments"]:
        case=assignment["case"]
        system,category,_=case.split("/")
        for arm in assignment["arms"]:
            if arm not in {"native_asrs","native_cdea_asrs"}:
                continue
            path=runs/case/arm
            result=read(path/"result.json")
            events=read(path/"reviews.json")
            if result["status"]!="abstain" or not events:
                continue
            event=events[-1]
            review=event.get("performance_semantic_shadow") or {}
            if (review.get("status")!="structurally_valid_code_assessment"
                    or review.get("comparative_verdict")!="undetermined"):
                continue
            entries,observations=verified_receipts(path)
            ns=read(path/"trace.json")["metadata"]["namespace"]
            ledger=EvidenceLedger(ns)
            for e,r in zip(entries,observations,strict=True):
                ledger.append(SimpleNamespace(step_id=r["step"],action_type="tool",
                    action_name=r["tool"],action_input=r["arguments"],observation=r["observation"],error=r["error"]))
                assert ledger.entries[-1]==e
            lead=event["lead_candidate"]
            candidate,info=code_conditions(ledger,lead,observable=True)
            before=prepare_packet(ledger,candidate,info)["packet"]
            assert before and before["packet_id"]==review["packet_id"]
            # Reconstruct prior offered frontier from exact historical
            # earlier receipt prefixes, rather than assuming an attempted
            # read was selected merely because it was offered.
            used=set()
            for earlier in events[:-1]:
                old=earlier.get("performance_semantic_shadow") or {}
                if old.get("status")!="structurally_valid_code_assessment" or old.get("comparative_verdict")!="undetermined":
                    continue
                prior=EvidenceLedger(ns)
                for e,r in zip(entries,observations,strict=True):
                    if e["step"]<=0 or e["step"]>=earlier["round"]:
                        continue
                    prior.append(SimpleNamespace(step_id=r["step"],action_type="tool",action_name=r["tool"],
                        action_input=r["arguments"],observation=r["observation"],error=r["error"]))
                c,i=code_conditions(prior,earlier["lead_candidate"],observable=True)
                g=earlier["asrs_decision"]
                # Only reconstruct native continuation histories in which
                # the original controller actually reserved a recovery.
                if arm=="native_asrs" and earlier.get("native_continuation"):
                    offer=code_discrimination(prior,c,i,old,dict(g,decision="abstain",terminal_status="stalled"),
                        earlier["runtime_plan"],remaining_models=3,used=set())
                    if offer:
                        used.add(offer[0])
            remaining_models=result["settings"]["models"]-result["model_calls"]
            offers=code_discrimination(ledger,candidate,info,review,event["asrs_decision"],event["runtime_plan"],
                remaining_models=remaining_models,used=used)
            row={"round":round_no,"case":case,"arm":arm,"terminal_step":event["round"],
                "current_packet_exact":True,"prior_frontiers_reconstructed":len(used),
                "remaining_tools":result["settings"]["tools"]-result["tools"],
                "remaining_models":remaining_models,"offered_channels":sorted(o["tool"] for o in offers[2]) if offers else [],
                "probes":[]}
            if offers and row["remaining_tools"]>0:
                with metadata_canary(root/"benchmark"/case) as guard:
                    registry=native.build_tool_registry(native.create_k8s_tools(str(root/"benchmark"/case),
                        system=native.TOOL_SYSTEM[system],fault_category=category))
                    for o in offers[2]:
                        _,admitted=select_check([o],ledger,registry)
                        if not admitted:
                            continue
                        wire=admitted[0]
                        args=validated_arguments(wire["tool"],wire["arguments"],registry,ns)
                        assert args is not None
                        assert not any(action_key(e["tool"],e["args"])==action_key(wire["tool"],args) for e in entries)
                        fork=deepcopy(ledger)
                        tools=ChargedNativeTools(native.ToolExecutor(registry),1)
                        action={"tool":wire["tool"],"arguments":args}
                        with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
                            receipt=execute_planned_read(fork,tools,action,append=append_observation)
                        assert ledger.entries==entries and tools.calls<=1
                        fresh,detail=code_conditions(fork,lead,observable=True)
                        packet=prepare_packet(fork,fresh,detail)["packet"]
                        effects=packet["effects"] if packet else []
                        new=[e for e in effects if e["ref"] not in {r["step"] for r in entries}]
                        kinds=Counter(KINDS.get(e["text"].partition(" | ")[0],"other_scoped_effect") if e["source"]=="GetAlerts" else "scoped_log" for e in new if e.get("effect_eligible"))
                        row["probes"].append({"tool":wire["tool"],"charged_snapshot_reads":tools.calls,
                            "read_status":receipt["status"],
                            "observed":receipt.get("receipt",{}).get("status")=="observed",
                            "packet_materially_changed":packet is not None and comparison_content(packet)!=comparison_content(before),
                            "new_eligible_effects":sum(e.get("effect_eligible") is True for e in new),
                            "new_compatible_effects":sum(compatible_effect(e,lead["root_cause"]) for e in new),
                            "new_effect_kinds":dict(kinds),"conditions_after":dict(fresh.conditions),
                            "new_diagnosis_established":False})
                assert guard["label_read_attempts"]==guard["canary_leaks"]==guard["prompt_requests"]==0
            rows.append(row)
            print(json.dumps({"asrs_effect_fork_probe":row},sort_keys=True),flush=True)
    assert rows
    report={"scope":"isolated_snapshot_read_not_model_counterfactual",
            "round":round_no,"rows":rows,"new_model_requests":0,"original_archive_unchanged":True}
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(report,indent=2,sort_keys=True))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("root","runs","out"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--round",type=int,required=True)
    a=p.parse_args()
    main(a.root.resolve(),a.runs.resolve(),a.out,a.round)
