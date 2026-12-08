"""Retrospective quality preflight over all 32 actual native trajectories.

The final draft is a retrospective probe, NOT a hypothesis known earlier.
Separately evaluate the candidates generated from each observed prefix.
No label reads, model calls, unobserved tool calls or simulated submissions.
A deterministic gate passing is review eligibility, NOT an acceptance or an
independent evidence rating. The original experiment scores are untouched.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(frozen,runs,aggregate,prior_audit):
    # Current research implementation, frozen original native adapter/data.
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from adapters import engine
    from native_baseline import native_module
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_competition_plan import competition_gaps
    from asrs_bounded import graded_decide,qualified_alternative
    from native_stop_recovery import continuation
    from performance_semantic_review import prepare_packet
    from asrs_semantic_stop import assess_semantic_stop
    from runtime.core import StepRecord
    from native_independent_evidence import ARMS,observations
    from asrs_draft_score import terminal_draft
    plan=read(runs/"plan.json")
    output=[]
    with engine(frozen) as runtime:
        native=native_module(frozen)
        rules=runtime.component.load_rules()
        for item in plan["assignments"]:
            case=item["case"]
            system,category,_=case.split("/")
            registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/case),
                system=native.TOOL_SYSTEM[system],fault_category=category))
            for arm in ARMS:
                path=runs/case/arm
                result=read(path/"result.json")
                trace=read(path/"trace.json")
                events=read(path/"reviews.json") if arm!="native_baseline" else []
                observations(path,arm,trace)  # verify all raw receipt provenance
                if result["status"]=="accept":
                    proposals=result["predictions"]
                else:
                    pred,reason=terminal_draft(result,events)
                    if pred is None:
                        output.append({"case":case,"arm":arm,"status":"no_valid_terminal_draft"})
                        continue
                    proposals=events[-1]["draft"]["top_3_predictions"]
                lead=proposals[0]["root_cause"]+"@"+proposals[0]["fault_object"]
                if arm=="native_baseline":
                    rows=[{"step":s["step_id"],"tool":s["action_name"],"arguments":s["action_input"],
                           "observation":s["observation"],"error":s["error"]}
                          for s in trace["steps"] if s["action_type"]=="tool"]
                else:
                    rows=read(path/"observations.json")
                ledger=EvidenceLedger(trace["metadata"]["namespace"])
                first_bml=first_gate=first_observed=None
                final=None
                def evaluate(proposals):
                    return evaluate_snapshot_candidates(ledger,proposals,runtime.component,rules,observable=True)
                def gate(evaluated,identity):
                    remaining=max(0,plan["settings"]["tools"]-len(ledger.entries))
                    comp=competition_gaps(evaluated,identity,ledger,registry,set(),remaining,include_material=True)
                    return graded_decide(evaluated,proposed=identity,format_valid=True,
                        remaining_tools=remaining,remaining_models=plan["settings"]["models"],
                        competition=comp,observable=True)
                for index,row in enumerate(rows,1):
                    ledger.append(StepRecord(step_id=row["step"],prompt="",raw_model_output="",
                        action_type="tool",action_name=row["tool"],action_input=row["arguments"],
                        observation=row["observation"],error=row["error"]))
                    evaluated=evaluate(proposals)
                    candidate,info=next((c,i) for c,i in evaluated if c.identity==lead)
                    decision=gate(evaluated,lead)
                    local=all(candidate.conditions[k]=="supported" for k in "BML")
                    if local and first_bml is None:
                        first_bml=index
                    if decision["decision"]=="accept" and first_gate is None:
                        first_gate=index
                    # No terminal draft is used in generating or qualifying
                    # these observed candidates. Compare identities only
                    # AFTER this prefix decision to avoid hindsight leakage.
                    observed=evaluate([])
                    qualified=[c.identity for c,_ in observed if gate(observed,c.identity)["decision"]=="accept"]
                    if len(qualified)==1 and first_observed is None:
                        first_observed={"receipt_index":index,"matches_terminal_lead":qualified[0]==lead}
                    final=(evaluated,candidate,info,decision)
                if final is None:
                    evaluated=evaluate(proposals)
                    candidate,info=next((c,i) for c,i in evaluated if c.identity==lead)
                    final=(evaluated,candidate,info,gate(evaluated,lead))
                evaluated,candidate,info,decision=final
                remaining_tools=max(0,plan["settings"]["tools"]-result["tools"])
                remaining_models=max(0,plan["settings"]["models"]-result["model_calls"])
                recovered=continuation(evaluated,lead,ledger,registry,decision,
                    remaining_tools=remaining_tools,remaining_models=remaining_models,previous_version=None)
                semantic_eligible=False
                shadow=(events[-1].get("performance_semantic_shadow") or {}) if events else {}
                if shadow:
                    # Only an actually recorded review, validated against the
                    # exact current packet, can change semantic eligibility.
                    packet=prepare_packet(ledger,candidate,info)["packet"]
                    if packet and packet["packet_id"]==shadow.get("packet_id"):
                        q=assess_semantic_stop(ledger,candidate,info,decision,{"selected":None},shadow,
                              draft_fresh=True,remaining_models=remaining_models)
                        semantic_eligible=q["decision"]=="eligible_for_experimental_review"
                alternative=qualified_alternative(evaluated,lead,observable=True) if decision["decision"]!="accept" else None
                output.append({"case":case,"arm":arm,"historical_status":result["status"],
                    "receipts":len(rows),"first_terminal_lead_local_bml":first_bml,
                    "first_terminal_lead_gate_eligibility":first_gate,
                    "first_unique_observed_gate_eligibility":first_observed,
                    "terminal_conditions":dict(candidate.conditions),
                    "terminal_independent_gate_eligible":decision["decision"]=="accept",
                    "terminal_recorded_semantic_eligible":semantic_eligible,
                    "terminal_continuation_eligible":recovered is not None,
                    "terminal_alternative_eligible":alternative is not None})
    # Join previously computed official scores only after all decisions.
    # No ground-truth read or use of scores by the diagnostic validators.
    official=read(aggregate/"score.json")
    scores={(r["case"],r["arm"]):r["metrics"]["JRA"] for r in official["per_case_metrics"]}
    verified=read(prior_audit)["eighth_native_audit"]["rows"]
    draft_correct={(r["case"],r["arm"]):r["terminal"]["draft_correct"]
                   for r in verified if r.get("terminal") and type(r["terminal"].get("draft_correct")) is bool}
    counts={a:Counter() for a in ARMS}
    for row in output:
        arm=row["arm"]
        a=counts[arm]
        a["planned"]+=1
        if "historical_status" not in row:
            a["no_valid_draft"]+=1
            continue
        key=(row["case"],arm)
        eligible=row["terminal_independent_gate_eligible"] or row["terminal_recorded_semantic_eligible"]
        a["terminal_review_eligible"]+=eligible
        a["terminal_continuation_eligible"]+=row["terminal_continuation_eligible"]
        a["terminal_alternative_eligible"]+=row["terminal_alternative_eligible"]
        a["prefix_terminal_lead_gate_before_last_receipt"]+=row["first_terminal_lead_gate_eligibility"] is not None and row["first_terminal_lead_gate_eligibility"]<row["receipts"]
        a["prefix_observed_unique_gate"]+=row["first_unique_observed_gate_eligibility"] is not None
        if row["historical_status"]=="accept" and key in scores:
            correct=scores[key]==1
            row["historical_accepted_correct"]=correct
            a["historical_correct_accepts"]+=correct
            a["historical_wrong_accepts"]+=not correct
            a["correct_accepts_review_eligible"]+=correct and eligible
            a["wrong_accepts_review_eligible"]+=not correct and eligible
        if row["historical_status"]=="abstain" and key in draft_correct:
            correct=draft_correct[key]
            row["historical_rejected_draft_correct"]=correct
            a["historical_correct_rejected_drafts"]+=correct
            a["correct_rejected_drafts_review_eligible"]+=correct and eligible
            a["correct_rejected_drafts_continuation_eligible"]+=correct and row["terminal_continuation_eligible"]
        print(json.dumps({"quality_prefix_row":row}))
    print(json.dumps({"quality_prefix_audit":{"arms":{a:dict(c) for a,c in counts.items()},
        "planned":len(output),"new_model_requests":0,"new_tool_calls":0,"label_reads":0,
        "scope":"retrospective_gate_eligibility_not_independent_review_or_predicted_accuracy"}}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--aggregate",type=Path,required=True)
    p.add_argument("--prior-audit",type=Path,required=True)
    a=p.parse_args()
    audit(a.frozen.resolve(),a.runs.resolve(),a.aggregate.resolve(),a.prior_audit.resolve())
