"""Offline scoring for research agent outputs. Never import from online agent.

Inputs are explicit paths. The evaluator may read labels; diagnostic agents must
not. Abstain counts as incorrect in unconditional JRA, not as a wrong accepted
answer. Process metrics use the original Cloud-OpsBench evidence matcher.
"""
import argparse
import json
from pathlib import Path
import sys
from statistics import mean

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/"agents"/"cloudops_agent"))

def score(result, annotation):
    from evaluation_utils.evaluator import evaluate_trajectory
    from evaluation_utils.schema import ToolCall, TrajectoryStep
    truth=annotation.result
    # Do not silently score unknown annotation schema or label format.
    if not isinstance(truth.get("fault_object"),str) or not isinstance(truth.get("root_cause"),str):
        raise ValueError("annotation.result must provide fault_object and root_cause; map actual source schema explicitly")
    prediction=result.get("prediction")
    accepted=result.get("decision")=="Accept"
    correct=bool(accepted and prediction and prediction.get("fault_object")==truth["fault_object"] and prediction.get("root_cause")==truth["root_cause"])
    # Preserve all call indices/cost. Invalid outputs must not receive
    # evidence credit, even when their fallback strings match patterns.
    steps=[TrajectoryStep(ToolCall(s["action_name"],s["action_input"]),s["observation"])
           for s in result["steps"] if s.get("status")=="recorded"]
    e=evaluate_trajectory(annotation,steps)
    total=len(result["steps"])
    return {"case_id":annotation.case_id,"accepted":accepted,"correct":correct,
            "jra":int(correct),"evidence_closure":bool(e.process_complete),
            "joint_evidence_correct":bool(correct and e.process_complete),
            "milestone_coverage":e.milestone_coverage,
            "evidence_order_coverage":e.evidence_order_coverage,
            "evidence_efficiency":e.evidence_tool_count/total if total else 0.0,
            "tool_calls":total,
            "valid_observation_calls":len(steps),
            "input_tokens":sum(c.get("input_tokens") or 0 for c in result.get("model_calls",[])),
            "output_tokens":sum(c.get("output_tokens") or 0 for c in result.get("model_calls",[])),
            "manual_review_milestones":list(e.manual_review_milestones)}

def aggregate(rows):
    if not rows: raise ValueError("no cases")
    n=len(rows)
    accepted=sum(r["accepted"] for r in rows)
    correct=sum(r["correct"] for r in rows)
    return {"cases":n,"acceptance_coverage":accepted/n,
            "jra":correct/n,"selective_accuracy":correct/accepted if accepted else None,
            "selective_risk":(accepted-correct)/accepted if accepted else None,
            "false_acceptance_rate_all_cases":(accepted-correct)/n,
            "evidence_closure":mean(r["evidence_closure"] for r in rows),
            "joint_evidence_correct":mean(r["joint_evidence_correct"] for r in rows),
            "mean_milestone_coverage":mean(r["milestone_coverage"] for r in rows),
            "mean_order_coverage":mean(r["evidence_order_coverage"] for r in rows),
            "mean_tool_calls":mean(r["tool_calls"] for r in rows),
            "mean_input_tokens":mean(r["input_tokens"] for r in rows),
            "mean_output_tokens":mean(r["output_tokens"] for r in rows)}

def main():
    from evaluation_utils.io import load_annotation
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True,type=Path,help="JSON array of {result: path, annotation: path}; paths relative to manifest")
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    pairs=json.loads(a.manifest.read_text(encoding="utf-8"))
    rows=[]
    for pair in pairs:
        res=json.loads((a.manifest.parent/pair["result"]).read_text(encoding="utf-8"))
        annotation=load_annotation(a.manifest.parent/pair["annotation"])
        rows.append(score(res,annotation))
    if len({r["case_id"] for r in rows})!=len(rows):
        raise ValueError("duplicate annotation case IDs")
    report={"summary":aggregate(rows),"cases":rows}
    a.output.parent.mkdir(parents=True,exist_ok=True)
    a.output.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding="utf-8")
    print(json.dumps(report["summary"],indent=2))

if __name__=="__main__":
    main()
