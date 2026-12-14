"""Identify one narrow duplicate-review opportunity; never change controller outcome."""
from copy import deepcopy
import json
from asrs_selective import clear

POLICY="same_packet_review_reuse_after_agent_redraft_shadow_v1"


def evidence_bytes(ledger):
    """Canonical full ordered receipt state, including failures and scope."""
    return json.dumps([ledger.namespace,ledger.entries],sort_keys=True,ensure_ascii=False,separators=(",",":"))


def make_ticket(issued,ledger):
    if not isinstance(issued,dict) or issued.get("review_phase")!="deferred_semantic_candidate_revision":
        return None
    if issued.get("strict_followups") or issued.get("review_attempts") or issued.get("decision")!="continue":
        return None
    suggestion=issued.get("semantic_redraft") or {}
    comparison=issued.get("performance_semantic_shadow") or {}
    lead=issued.get("lead_candidate") or {}
    if not all(isinstance(z,dict) for z in (suggestion,comparison,lead)):
        return None
    if not all(isinstance(lead.get(k),str) and lead[k] for k in ("root_cause","fault_object")):
        return None
    cause=comparison.get("selected_cause")
    obj=lead["fault_object"]
    if (not isinstance(cause,str) or not cause or cause==lead["root_cause"] or not obj.startswith("app/")
            or suggestion.get("candidate")!=f"{cause}@{obj}"
            or suggestion.get("native_acceptance_authorized") is not False
            or suggestion.get("packet_id")!=comparison.get("packet_id")
            or suggestion.get("effect_ref")!=comparison.get("effect_ref")
            or suggestion.get("source_indications")!=comparison.get("code_indications")):
        return None
    if (comparison.get("status")!="structurally_valid_code_assessment"
            or comparison.get("comparative_verdict")!="code_more_supported"
            or comparison.get("reused") or comparison.get("model_calls")!=1
            or comparison.get("native_acceptance_authorized") is not False
            or type(comparison.get("request_round")) is not int
            or comparison["request_round"]<=0
            or type(comparison.get("effect_ref")) is not int
            or not comparison.get("code_indications") or comparison.get("unknown_source_count")!=0
            or type(comparison.get("reviewed_source_count")) is not int or comparison["reviewed_source_count"]<=0):
        return None
    return dict(issued=issued.get("round"),namespace=ledger.namespace,object=obj,
                alternative=suggestion["candidate"],packet=comparison["packet_id"],
                comparison_round=comparison["request_round"],proof=evidence_bytes(ledger),
                binding=deepcopy({k:comparison.get(k) for k in ("status","comparative_verdict","selected_cause",
                          "effect_ref","code_indications","unknown_source_count","reviewed_source_count",
                          "native_acceptance_authorized")}),policy=POLICY)


def assess(ticket,ledger,gate,qualification,review,*,draft_fresh,consecutive):
    reasons=[]
    if not isinstance(ticket,dict) or ticket.get("policy")!=POLICY:
        return {"policy":POLICY,"shadow_eligible":False,"reasons":["no_validated_redraft_ticket"],"acceptance_authorized":False}
    if not consecutive or not draft_fresh:
        reasons.append("not_the_next_fresh_draft")
    if ledger.namespace!=ticket["namespace"] or evidence_bytes(ledger)!=ticket["proof"]:
        reasons.append("receipt_scope_or_bytes_changed")
    if (gate.get("proposed")!=ticket["alternative"] or gate.get("terminal_status")!="stalled"
            or gate.get("decision")!="abstain" or not clear(gate)):
        reasons.append("current_scope_or_competition_unresolved")
    if (qualification.get("candidate")!=ticket["alternative"]
            or qualification.get("decision")!="eligible_for_experimental_review"
            or qualification.get("required_next_action")!="numbered_review"
            or qualification.get("reasons")!=[]):
        reasons.append("existing_policy_not_qualified")
    if (review.get("packet_id")!=ticket["packet"] or review.get("request_round")!=ticket["comparison_round"]
            or review.get("reused") is not True or review.get("model_calls")!=0
            or any(review.get(k)!=v for k,v in ticket["binding"].items())):
        reasons.append("exact_prior_comparison_not_recovered")
    return {"policy":POLICY,"shadow_eligible":not reasons,"reasons":reasons,
            "acceptance_authorized":False,"current_next_gate":qualification.get("required_next_action")}
