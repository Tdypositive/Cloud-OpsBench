"""Label-free retrospective reachability over all native development drafts.

Apply the CURRENT actual combined-arm planner and deterministic stop
controller to each archived terminal evidence state. This is a common
counterfactual investigation probe, NOT a simulation of each factorial
arm: ASRS-only does not automatically dispatch CDEA reads in live runs.
Do not change draft, fabricate a review, or count gate eligibility as
acceptance. No model requests. Only the original snapshot tool executor.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(frozen,runs,prefix):
    sys.path.insert(0,str(frozen/"agents/cloudops_skill_agent"))
    from adapters import engine
    from native_baseline import native_module
    from native_independent_evidence import ARMS,observations
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    from snapshot_read_plan import snapshot_read_plan
    from asrs_bounded import graded_decide,qualified_alternative
    from asrs_stop import choose,Action
    from cdea_actions import validated_arguments
    from observation_helpers import action_key
    from performance_semantic_review import prepare_packet
    from runtime.core import StepRecord
    from asrs_draft_score import terminal_draft
    plan=read(runs/"plan.json")
    results=[]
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
                trace=read(path/"trace.json")
                result=read(path/"result.json")
                observations(path,arm,trace)
                events=read(path/"reviews.json") if arm!="native_baseline" else []
                if result["status"]=="accept":
                    proposals=result["predictions"]
                else:
                    pred,_=terminal_draft(result,events)
                    if pred is None:
                        results.append({"case":case,"arm":arm,"termination":"no_terminal_draft",
                                        "reads":[],"gate_eligible":False})
                        continue
                    proposals=events[-1]["draft"]["top_3_predictions"]
                lead=proposals[0]["root_cause"]+"@"+proposals[0]["fault_object"]
                rows=([{"step":s["step_id"],"tool":s["action_name"],"arguments":s["action_input"],
                        "observation":s["observation"],"error":s["error"]}
                       for s in trace["steps"] if s["action_type"]=="tool"]
                      if arm=="native_baseline" else read(path/"observations.json"))
                ledger=EvidenceLedger(trace["metadata"]["namespace"])
                for row in rows:
                    ledger.append(StepRecord(step_id=row["step"],prompt="",raw_model_output="",
                        action_type="tool",action_name=row["tool"],action_input=row["arguments"],
                        observation=row["observation"],error=row["error"]))
                executor=native.ToolExecutor(registry)
                attempted=set()
                reads=[]
                initial=None
                remaining_models=max(0,plan["settings"]["models"]-result["model_calls"])
                # Bound THIS audit only. Reaching the cap is not proof of
                # unreachable evidence; no change to the live shared budget.
                audit_limit=16
                for iteration in range(audit_limit+1):
                    remaining_tools=max(0,plan["settings"]["tools"]-result["tools"]-len(reads))
                    evaluated=evaluate_snapshot_candidates(ledger,proposals,runtime.component,rules,observable=True)
                    candidate,info=next((c,i) for c,i in evaluated if c.identity==lead)
                    if initial is None:
                        initial=dict(candidate.conditions)
                    runtime_plan,action=snapshot_read_plan(evaluated,lead,ledger,registry,attempted,
                        remaining_tools,"cdea",investigate_competitors=True,include_material_rivals=True,
                        multi_candidate=True,include_semantic_sources=True)
                    decision=graded_decide(evaluated,proposed=lead,format_valid=True,
                        remaining_tools=remaining_tools,remaining_models=remaining_models,
                        next_action=action,next_action_model_cost=2,
                        competition=runtime_plan.get("competition_gaps"),observable=True)
                    alternative=(qualified_alternative(evaluated,lead,observable=True)
                                 if decision["decision"]=="abstain" and decision.get("terminal_status")=="stalled" else None)
                    choice=choose(decision,remaining_tools=remaining_tools,remaining_models=remaining_models,
                        draft_fresh=not reads,alternative=alternative,
                        read_available=bool(action is not None and runtime_plan.get("selected")
                                            and runtime_plan["selected"] not in attempted))
                    if choice.action!=Action.READ:
                        termination=choice.action.value
                        break
                    if iteration==audit_limit:
                        termination="audit_read_limit"
                        break
                    tool,args=action["tool"],action["arguments"]
                    canonical=validated_arguments(tool,args,registry,ledger.namespace)
                    if canonical is None:
                        raise ValueError("Unregistered or out-of-scope audit action")
                    prior={action_key(e["tool"],a) for e in ledger.entries
                           if (a:=validated_arguments(e["tool"],e["args"],registry,ledger.namespace)) is not None}
                    if action_key(tool,canonical) in prior:
                        raise ValueError("Planner attempted a previous scoped read")
                    attempted.add(runtime_plan["selected"])
                    response=executor.execute(tool,canonical)
                    ref=min([0]+[e["step"] for e in ledger.entries])-1
                    ledger.append(StepRecord(step_id=ref,prompt="",raw_model_output="",
                        action_type="tool",action_name=tool,action_input=canonical,
                        observation=response.get("observation"),error=response.get("error")))
                    reads.append({"tool":tool,"status":ledger.entries[-1]["status"]})
                semantic=prepare_packet(ledger,candidate,info)
                gate_eligible=decision["decision"]=="accept" and choice.action in {Action.REVIEW,Action.REDRAFT}
                results.append({"case":case,"arm":arm,"historical_status":result["status"],
                    "initial_conditions":initial,"final_conditions":dict(candidate.conditions),
                    "reads":reads,"termination":termination,"gate_eligible":gate_eligible,
                    "semantic_packet_ready":semantic["packet"] is not None,
                    "gate_reason":decision["reason"],"terminal_status":decision["terminal_status"],
                    "alternative_eligible":alternative is not None})
    # Historical correctness is joined AFTER completing all investigations.
    old={}
    for line in prefix.read_text(encoding="utf-8").splitlines():
        row=json.loads(line).get("quality_prefix_row")
        if row is not None:
            old[(row["case"],row["arm"])]=row
    counts={a:Counter() for a in ARMS}
    for row in results:
        a=counts[row["arm"]]
        a["planned"]+=1
        a["offline_reads"]+=len(row["reads"])
        a["gate_eligible"]+=row["gate_eligible"]
        a["semantic_packet_ready"]+=row.get("semantic_packet_ready",False)
        a["termination_"+row["termination"]]+=1
        prev=old.get((row["case"],row["arm"]),{})
        correct=prev.get("historical_accepted_correct",prev.get("historical_rejected_draft_correct"))
        if type(correct) is bool:
            row["historical_draft_correct"]=correct
            a["correct_drafts" if correct else "wrong_drafts"]+=1
            a["correct_gate_eligible" if correct else "wrong_gate_eligible"]+=row["gate_eligible"]
            if prev.get("historical_status")=="abstain" and correct:
                a["correct_rejected_drafts"]+=1
                a["correct_rejected_now_gate_eligible"]+=row["gate_eligible"]
                a["correct_rejected_semantic_ready_not_gate_eligible"]+=bool(row.get("semantic_packet_ready") and not row["gate_eligible"])
        print(json.dumps({"quality_reachability_row":row}))
    print(json.dumps({"quality_reachability_audit":{"arms":{a:dict(c) for a,c in counts.items()},
        "planned":len(results),"offline_snapshot_reads":sum(len(r["reads"]) for r in results),
        "new_model_requests":0,"label_reads":0,
        "scope":"common_counterfactual_combined_planner_reachability_not_native_arm_accuracy_or_independent_review"}}))


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--frozen",type=Path,required=True)
    p.add_argument("--runs",type=Path,required=True)
    p.add_argument("--prefix",type=Path,required=True)
    a=p.parse_args()
    audit(a.frozen.resolve(),a.runs.resolve(),a.prefix.resolve())
