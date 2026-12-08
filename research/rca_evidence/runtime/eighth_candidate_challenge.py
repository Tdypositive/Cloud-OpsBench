"""Challenge the current gate with actual ranked draft alternatives.

For each archived terminal evidence state, evaluate all distinct submitted
candidate identities (including ranks 2/3). Preserve the complete original
candidate set plus observation-generated candidates; change only the
proposed identity passed to the gate. Do not invent candidates, fabricate
reviews, acquire new evidence, or access labels during evaluation.
Official labels are joined in a separate post-evaluation phase.
This is correlated retrospective candidate-level stress testing, not an
independent live trial or an estimate of model error rates.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(frozen,runs):
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from adapters import engine
    from native_baseline import native_module
    from native_independent_evidence import ARMS,observations
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_competition_plan import competition_gaps
    from asrs_bounded import graded_decide
    from snapshot_read_plan import snapshot_read_plan
    from performance_semantic_review import prepare_packet
    from runtime.core import StepRecord
    from asrs_draft_score import terminal_draft
    plan=read(runs/"plan.json")
    records=[]
    with engine(frozen) as runtime:
        native=native_module(frozen)
        rules=runtime.component.load_rules()
        for assignment in plan["assignments"]:
            case=assignment["case"]
            system,category,_=case.split("/")
            registry=native.build_tool_registry(native.create_k8s_tools(str(frozen/"benchmark"/case),
                system=native.TOOL_SYSTEM[system],fault_category=category))
            for arm in ARMS:
                path=runs/case/arm
                result=read(path/"result.json")
                trace=read(path/"trace.json")
                events=read(path/"reviews.json") if arm!="native_baseline" else []
                observations(path,arm,trace)
                if result["status"]=="accept":
                    proposals=result["predictions"]
                else:
                    pred,_=terminal_draft(result,events)
                    if pred is None:
                        raise ValueError("Archived terminal draft unavailable")
                    proposals=events[-1]["draft"]["top_3_predictions"]
                if len(proposals)!=3:
                    raise ValueError("Expected original ranked top-three draft")
                # Deduplicate only exact candidate identities, preserving
                # original first rank. Repeated labels aren't independent tests.
                unique={}
                for index,p in enumerate(proposals,1):
                    identity=p["root_cause"]+"@"+p["fault_object"]
                    unique.setdefault(identity,(index,p))
                rows=([{"step":s["step_id"],"tool":s["action_name"],"arguments":s["action_input"],
                        "observation":s["observation"],"error":s["error"]}
                       for s in trace["steps"] if s["action_type"]=="tool"]
                      if arm=="native_baseline" else read(path/"observations.json"))
                ledger=EvidenceLedger(trace["metadata"]["namespace"])
                for row in rows:
                    ledger.append(StepRecord(step_id=row["step"],prompt="",raw_model_output="",
                        action_type="tool",action_name=row["tool"],action_input=row["arguments"],
                        observation=row["observation"],error=row["error"]))
                evaluated=evaluate_snapshot_candidates(ledger,[p for _,p in unique.values()],
                    runtime.component,rules,observable=True)
                remaining_tools=max(0,plan["settings"]["tools"]-result["tools"])
                remaining_models=max(0,plan["settings"]["models"]-result["model_calls"])
                for identity,(rank,p) in unique.items():
                    candidate,info=next((c,i) for c,i in evaluated if c.identity==identity)
                    # Same candidate set, identical raw observations. Test
                    # ASRS-only and combined eligibility separately.
                    comp=competition_gaps(evaluated,identity,ledger,registry,set(),remaining_tools,
                                          include_material=True)
                    plain=graded_decide(evaluated,proposed=identity,format_valid=True,
                        remaining_tools=remaining_tools,remaining_models=remaining_models,
                        competition=comp,observable=True)
                    plan_result,action=snapshot_read_plan(evaluated,identity,ledger,registry,set(),
                        remaining_tools,"cdea",investigate_competitors=True,include_material_rivals=True,
                        multi_candidate=True,include_semantic_sources=True)
                    combined=graded_decide(evaluated,proposed=identity,format_valid=True,
                        remaining_tools=remaining_tools,remaining_models=remaining_models,
                        next_action=action,next_action_model_cost=2,
                        competition=plan_result.get("competition_gaps"),observable=True)
                    ready=prepare_packet(ledger,candidate,info)["packet"] is not None
                    records.append((case,arm,rank,p,dict(candidate.conditions),
                        plain["decision"],combined["decision"],ready))
    # Only after every gate decision is frozen in memory, read the official
    # evaluator's existing labels. No labels/identities/raw text in output.
    from evaluation import prediction_scores,load_ground_truth
    counts={a:Counter() for a in ARMS}
    cases={}
    for case,arm,rank,p,conditions,plain,combined,ready in records:
        if case not in cases:
            _,category,name=case.split("/")
            cases[case]=load_ground_truth(frozen/"process-label/boutique"/category,name)
        correct=prediction_scores([p],cases[case])["JRA"]==1
        a=counts[arm]
        group="correct" if correct else "wrong"
        a["candidate_tests"]+=1
        a[group]+=1
        a[group+"_asrs_only_gate_eligible"]+=plain=="accept"
        a[group+"_combined_gate_eligible"]+=combined=="accept"
        a[group+"_combined_continue"]+=combined=="continue"
        a[group+"_semantic_packet_ready"]+=ready
        if rank>1:
            a["lower_rank_"+group]+=1
            a["lower_rank_"+group+"_combined_gate_eligible"]+=combined=="accept"
        print(json.dumps({"candidate_challenge_row":{"case":case,"arm":arm,"original_rank":rank,
            "official_candidate_correct":correct,"conditions":conditions,
            "asrs_only_gate":plain,"combined_gate":combined,"semantic_packet_ready":ready}}))
    print(json.dumps({"candidate_challenge_audit":{
        "arms":{a:dict(c) for a,c in counts.items()},"candidate_tests":len(records),
        "unique_cases":len(cases),"new_model_requests":0,"new_tool_calls":0,
        "label_access":"post_gate_official_scoring_only",
        "scope":"correlated_archived_ranked_candidate_stress_test_not_live_accuracy_or_semantic_acceptance"}}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    a=p.parse_args()
    audit(a.frozen.resolve(),a.runs.resolve())
