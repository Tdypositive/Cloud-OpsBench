"""Replay existing decisions and immutable responses, never model a new answer."""
from collections import Counter
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/"research/rca_evidence/runtime"))
sys.path.insert(0,str(ROOT/"agents/cloudops_skill_agent"))
from asrs_draft_score import review_loss_bucket, review_loss_summary
from asrs_semantic_stop import assess_semantic_stop
from asrs_adaptive_review import normalize_incident_response
from adapters import engine
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_node_scope import assess_nodes
from asrs_bounded import graded_decide
from evidence_ledger import EvidenceLedger
from evaluation import load_ground_truth, prediction_scores
from performance_semantic_review import prepare_packet as performance_packet
from code_semantic_review import prepare_packet as code_packet
from semantic_response_normalization import normalize_response
from semantic_partial_evidence import inspect_partial
import asrs_selective as selective


def read(path):
    return json.loads(path.read_text())


def replay(folder, event):
    before = event.get("native_gate_before_semantic") or event["asrs_decision"]
    review = event.get("performance_semantic_shadow") or {}
    journal = {r["round"]:r for r in map(json.loads,(folder/"model.jsonl").read_text().splitlines())}
    incident = event.get("bounded_incident_review") or {}
    if incident.get("status") == "semantic_review_invalid_response":
        row = journal[incident["request_round"]]
        p = json.loads(row["prompt"].rsplit("\n",1)[-1])
        checked, _ = normalize_incident_response(p,json.loads(row["text"]))
        return "incident_revalidated_final_still_required" if checked is not None else "incident_invalid"
    if not review.get("request_round"):
        return "no_comparison"
    ledger = EvidenceLedger(read(folder/"trace.json")["metadata"]["namespace"])
    for r in read(folder/"observations.json"):
        ledger.append(SimpleNamespace(step_id=r["step"],action_name=r["tool"],
            action_input=r["arguments"],observation=r["observation"],error=r["error"]))
    proposed = selective.current_identity(event["draft"], event["lead_candidate"])
    if not proposed or proposed != before.get("proposed"):
        return "unbound_lead"
    with engine(ROOT) as runtime:
        rows = evaluate_snapshot_candidates(ledger,event["draft"]["top_3_predictions"],
            runtime.component,runtime.component.load_rules(),observable=True)
        rows = assess_nodes(ledger, rows, proposed)
        replayed = graded_decide(rows,proposed=proposed,format_valid=True,
            remaining_tools=0,remaining_models=0,observable=True,
            competition=event["runtime_plan"].get("competition_gaps"))
    if (replayed["conditions"] != before["conditions"] or
            replayed.get("observable_competition") != before.get("observable_competition")):
        return "historical_gate_did_not_reproduce"
    candidate, info = next(row for row in rows if row[0].identity==proposed)
    if event["strict_followups"]:
        return "fresh_draft_required" if selective.comparison_ready(ledger,candidate,info) else "no_eligible_packet"
    row = journal[review["request_round"]]
    if row.get("finish_reason")!="stop":
        return "no_complete_response"
    code = info.get("validator")=="snapshot_code_defect_context"
    p = (code_packet if code else performance_packet)(ledger,candidate,info)["packet"]
    if not p or p["packet_id"]!=row["packet_id"]:
        return "no_current_effect_packet"
    raw = json.loads(row["text"])
    checked = (selective.code_response if code else normalize_response)(p,raw)
    if checked is None:
        return "response_still_invalid"
    if code:
        checked["prompt_policy"]=selective.PROMPT
    else:
        partial=inspect_partial(p,raw)
        if partial:
            checked["local_source_evidence"]=partial
    checked.update(model_calls=review.get("model_calls"),request_round=row["round"])
    # Replay the gate preceding any execution failure, retaining the
    # original action report and never synthesizing a model response.
    q=assess_semantic_stop(ledger,candidate,info,replayed,event["runtime_plan"],checked,
                           draft_fresh=True,remaining_models=0,selective=True)
    return "comparison_eligible" if q["required_next_action"]==selective.REUSE else "insufficient"


def main(root):
    plan=read(root/"plan.json")
    counts=Counter()
    for assignment in plan["assignments"]:
        case=assignment["case"]
        arm="native_cdea_asrs"
        folder=root/case/arm
        events=read(folder/"reviews.json")
        result=read(folder/"result.json")
        _,category,name=case.split("/")
        truth=load_ground_truth(ROOT/"process-label/boutique"/category,name)
        bucket=review_loss_bucket(result,events,lambda lead:prediction_scores([lead],truth)["JRA"]==1)
        counts[bucket]+=1
        effect=replay(folder,events[-1]) if events else "no_draft"
        print(json.dumps(dict(case=case,original_status=result["status"],loss_bucket=bucket,
            fixed_response_check=effect)))
    print(json.dumps(dict(archived_loss=review_loss_summary(counts),new_requests=0,
                          live_outcomes_estimated=False)))


if __name__=="__main__":
    main(Path(sys.argv[1]))
