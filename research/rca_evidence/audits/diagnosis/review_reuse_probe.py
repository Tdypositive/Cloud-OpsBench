"""Offline-only veto. Cannot grant acceptance or modify the evidence ledger."""
from code_semantic_review import compatible_effect, CAUSES
from performance_semantic_review import digest


def narrows_code_effect(packet, review):
    """A necessary check for this ablation, never evidence of execution."""
    if not isinstance(packet,dict) or not isinstance(review,dict):
        return False
    if (packet.get("schema") != "code_comparison_v2" or
            packet.get("candidate_causes") != sorted(CAUSES) or
            review.get("status") != "structurally_valid_code_assessment" or
            review.get("comparative_verdict") != "code_more_supported" or
            digest({k:v for k,v in packet.items() if k!="packet_id"}) != packet.get("packet_id") or
            review.get("packet_id") != packet.get("packet_id")):
        return False
    idx, ref = review.get("effect_id"), review.get("effect_ref")
    if type(idx) is not int or type(ref) is not int:
        return False
    matches = [e for e in packet["effects"] if e["id"] == idx]
    if len(matches) != 1 or matches[0]["ref"] != ref:
        return False
    compatible = {c for c in CAUSES if compatible_effect(matches[0],c)}
    return review.get("selected_cause") in compatible and compatible < set(CAUSES)


def retain_reuse(original, packet, review):
    if not original:
        return False
    if review.get("status") != "structurally_valid_code_assessment":
        return original
    return narrows_code_effect(packet,review)
