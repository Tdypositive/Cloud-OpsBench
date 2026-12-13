"""Post-run diagnostic draft scoring, separate from official native metrics.

Correctness of a withheld draft is NOT proof of evidence sufficiency.
Only a terminal native accept/abstain and its matching final graded event
are eligible. No fallback to an earlier draft after timeout or repair.
This module is imported only in the post-run scoring phase.
"""
from collections import Counter
import json


def terminal_draft(result, events):
    status=result.get("status")
    if events and events[-1].get("execution_limit"):
        return None,"execution_limit"
    if status not in {"accept","abstain"}:
        return None,"nonterminal_or_budget_status"
    if not events:
        return None,"missing_submit"
    event=events[-1]
    if event.get("asrs_policy") not in {"graded_bounded","observable_sufficient"} or event.get("decision")!=status:
        return None,"terminal_event_mismatch"
    if event.get("asrs_error"):
        return None,"validator_error"
    gate=event.get("asrs_decision",{})
    draft=event.get("draft")
    rows=draft.get("top_3_predictions",[]) if isinstance(draft,dict) else []
    if not isinstance(rows,list) or not rows or not isinstance(rows[0],dict) or rows[0].get("rank")!=1:
        return None,"missing_rank_one"
    pred={k:rows[0].get(k) for k in ("root_cause","fault_object")}
    if not all(isinstance(v,str) and v for v in pred.values()):
        return None,"invalid_identity"
    lead=event.get("lead_candidate",{})
    if (not isinstance(lead,dict) or any(lead.get(k)!=v for k,v in pred.items())
            or gate.get("proposed")!=pred["root_cause"]+"@"+pred["fault_object"]
            or gate.get("decision")!=status):
        return None,"terminal_candidate_mismatch"
    native=result.get("predictions") or []
    if status=="accept":
        if not native or any(native[0].get(k)!=v for k,v in pred.items()):
            return None,"native_prediction_mismatch"
    elif native:
        return None,"native_prediction_mismatch"
    return pred,None


def draft_scores(root,output,plan,*,prediction_scores,load_ground_truth):
    rows=[]
    arms={}
    for arm in plan["arms"]:
        if arm not in {"direct_graded","cdea_graded","legacy_cdea_graded","direct_observable","cdea_observable","direct_semantic_shadow","cdea_semantic_shadow","direct_semantic_assisted","cdea_semantic_assisted"}:
            continue
        counts=Counter()
        for item in plan["assignments"]:
            case=item["case"]
            dest=output/case/arm
            counts["planned"]+=1
            if not (dest/"result.json").is_file() or not (dest/"reviews.json").is_file():
                counts["missing_run"]+=1
                continue
            result=json.loads((dest/"result.json").read_text(encoding="utf-8"))
            events=json.loads((dest/"reviews.json").read_text(encoding="utf-8"))
            pred,reason=terminal_draft(result,events)
            if pred is None:
                counts[reason]+=1
                continue
            _,category,name=case.split("/")
            labels=root/"process-label/boutique"/category
            if not (labels/name/"milestone.json").is_file():
                counts["missing_process_label"]+=1
                continue
            metrics=prediction_scores([pred],load_ground_truth(labels,name))
            status=result["status"]
            correct=metrics["JRA"]==1
            counts["scored"]+=1
            counts[status+("_correct" if correct else "_incorrect")]+=1
            rows.append({"case":case,"arm":arm,"native_status":status,"draft_metrics":metrics})
        correct=counts["accept_correct"]+counts["abstain_correct"]
        rejected=counts["abstain_correct"]+counts["abstain_incorrect"]
        arms[arm]={"counts":dict(counts),
            "correct_draft_rejection_rate":counts["abstain_correct"]/correct if correct else None,
            "rejected_draft_correctness":counts["abstain_correct"]/rejected if rejected else None}
    return {"scope":"post_run_terminal_draft_correctness_not_evidence_sufficiency_or_official_score",
            "arms":arms,"rows":rows}


def review_loss_bucket(result, events, correct):
    """Offline only. Count a lost lead even if the review protocol failed.

    A pre-followup draft can be scored descriptively, never submitted here.
    Never use an earlier draft to fill in a later failed diagnosis.
    """
    from asrs_selective import current_identity
    if not events:
        return "no_draft"
    e = events[-1]
    proposed = current_identity(e.get("draft"), e.get("lead_candidate"))
    gate = e.get("asrs_decision") or {}
    if not proposed or gate.get("proposed") != proposed:
        return "unbound_draft"
    status = result["status"]
    if status in ("accept","abstain"):
        lead, _ = terminal_draft(result,events)
        if lead is None:
            return "unbound_draft"
    elif (status in ("format_incomplete","run_failure") and not result.get("predictions")
          and (e.get("review_execution_failure") or e.get("review_attempts"))):
        status = "review_failed"
    else:
        return "other_nonterminal"
    return status + ("_correct" if correct(e["lead_candidate"]) else "_incorrect")


def review_loss_summary(counts):
    total = sum(counts.get(k+"_correct",0) for k in ("accept","abstain","review_failed"))
    retained = counts.get("accept_correct",0)
    return dict(counts=dict(counts), scorable_correct_leads=total,
                lost_correct_leads=total-retained, correct_lead_loss_rate=(total-retained)/total if total else None,
                scope="last_bound_lead_including_failed_reviews_not_official_JRA")
