"""Replay current observation-only validators on complete historical archives.

This is a fixed-record, post-run counterfactual input audit, not an Agent
rerun. The historical terminal draft is used only for terminal readiness;
CDEA effect accounting uses observation-only prefixes and receipt ownership.
No new tools, provider calls, label reads, or historical score changes.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from types import SimpleNamespace


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def main(frozen,current,runs,structural,out):
    sys.path.insert(0,str(current/"research/rca_evidence/runtime"))
    from adapters import engine
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_draft_score import terminal_draft
    from acquisition_effect_audit import audit_receipts
    from native_main_experiment import arm_path
    historical=read(structural)["rows"]
    rows=[]
    ready={"ready_for_code_comparison","ready_for_semantic_review"}
    with engine(frozen) as runtime:
        rules=runtime.component.load_rules()
        def evaluate(ledger,proposals=()):
            return evaluate_snapshot_candidates(ledger,proposals,runtime.component,rules,observable=True)
        for old in historical:
            case,arm=old["case"],old["arm"]
            if arm=="native_baseline":
                continue
            path=arm_path(runs,case,arm)
            namespace=read(path/"trace.json")["metadata"]["namespace"]
            observations=read(path/"observations.json")
            entries=read(path/"ledger.json")
            ledger=EvidenceLedger(namespace)
            acquisition=audit_receipts(ledger,observations,entries,read(path/"advice.json"),evaluate)
            row={"case":case,"arm":arm,"historical_status":old["status"],
                 "observations":len(entries),"acquisition":{k:v for k,v in acquisition.items() if k!="reads"}}
            draft,reason=terminal_draft(read(path/"result.json"),read(path/"reviews.json"))
            if draft is not None:
                identity=draft["root_cause"]+"@"+draft["fault_object"]
                proposals=read(path/"reviews.json")[-1]["draft"]["top_3_predictions"]
                evaluated=evaluate(ledger,proposals)
                candidate,info=next((c,i) for c,i in evaluated if c.identity==identity)
                validator=info.get("validator")
                if validator=="snapshot_code_defect_context":
                    from code_semantic_review import prepare_packet
                    prepared=prepare_packet(ledger,candidate,info)
                elif validator=="snapshot_performance_context":
                    from performance_semantic_review import prepare_packet
                    prepared=prepare_packet(ledger,candidate,info)
                else:
                    prepared={"status":"not_semantic_comparator","packet":None}
                packet=prepared["packet"]
                previous=old["terminal"]
                old_sem=previous.get("semantic_status")
                historical_ready=old_sem in ready or old_sem in {
                    "structurally_valid_code_assessment","structurally_valid_semantic_assessment",
                    "semantic_review_invalid_response","semantic_review_incomplete_response",
                    "semantic_review_provider_failure"}
                row["terminal"]={"historical_correct":previous.get("draft_correct"),
                    "historical_conditions":previous.get("conditions"),
                    "current_conditions":dict(candidate.conditions),
                    "historical_semantic_status":old_sem,"current_input_status":prepared["status"],
                    "historical_packet_available":historical_ready,
                    "current_packet_available":packet is not None,
                    "current_source_count":len(packet["sources"]) if packet else 0,
                    "scope":"terminal_archived_observations_not_new_model_verdict"}
                # Replay only the admission decision at the archived terminal
                # boundary. Never invent a comparator response or new draft.
                if old["status"]=="abstain":
                    from asrs_competitive_revision import choose_ready_alternative
                    from asrs_obstacles import zero_read_reconsideration_key
                    event=read(path/"reviews.json")[-1]
                    result=read(path/"result.json")
                    selected=choose_ready_alternative(ledger,evaluated,identity,
                        event["asrs_decision"],event["runtime_plan"],
                        event.get("performance_semantic_shadow"),
                        remaining_models=result["settings"]["models"]-result["model_calls"],
                        used=set())
                    report=event.get("native_gap_reachability") or {}
                    key=zero_read_reconsideration_key(ledger,evaluated,identity,report)
                    row["competitive_revision_replay"]={
                        "ready_alternative_admitted":selected is not None,
                        "comparison_candidate":selected[1].identity if selected else None,
                        "source_count":len(selected[3]["sources"]) if selected else 0,
                        "prior_strict_followup_count":len(event.get("strict_followups",[])),
                        "no_read_reconsideration_content_key_available":key is not None,
                        "scope":"terminal_admission_only_not_model_verdict_or_acceptance",
                        "new_model_requests":0}
                    print(json.dumps({"competitive_revision_replay":dict(row["competitive_revision_replay"],
                        case=case,arm=arm)},sort_keys=True))
            else:
                row["terminal_unavailable"]=reason
            rows.append(row)
            print(json.dumps({"current_historical_replay":row},sort_keys=True))
    held=[r["terminal"] for r in rows if r["historical_status"]!="accept"
          and r.get("terminal",{}).get("historical_correct") is True]
    counts=Counter(t["current_input_status"] for t in held)
    acquisition_keys=("cdea_read_attempts","usable_observations",
        "usable_reads_with_source_input_progress","displayed_source_batches_completed",
        "usable_reads_with_receipt_bound_progress","usable_reads_with_competition_progress")
    summary={"historical_runs":len(historical),"treatment_runs":len(rows),
             "correct_held_drafts":len(held),"correct_held_current_input_status":dict(counts),
             "correct_held_newly_ready":sum(t["current_packet_available"] and not t["historical_packet_available"] for t in held),
             "correct_held_current_ready":sum(t["current_packet_available"] for t in held),
             "correct_held_binding_unknown_to_supported":sum(
                 (t["historical_conditions"] or {}).get("B")=="unknown" and
                 t["current_conditions"]["B"]=="supported" for t in held),
             "acquisition_totals":{k:sum(r["acquisition"][k] for r in rows) for k in acquisition_keys},
             "historical_score_changed":False,"new_model_requests":0,"new_tool_calls":0,
             "semantic_correctness_established":False}
    out.write_text(json.dumps({"summary":summary,"rows":rows},indent=2,sort_keys=True),encoding="utf-8")
    print(json.dumps({"current_historical_replay_summary":summary},sort_keys=True))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ("frozen","current","runs","structural","out"):
        p.add_argument("--"+arg,type=Path,required=True)
    a=p.parse_args()
    main(a.frozen.resolve(),a.current.resolve(),a.runs.resolve(),a.structural.resolve(),a.out.resolve())
