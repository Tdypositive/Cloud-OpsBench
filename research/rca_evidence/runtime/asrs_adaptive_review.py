"""Provider-free adaptive review policy primitives.

No case labels, tool execution, verdict changes or causal-condition promotion.
The old runtime and historical experiment validators do not call these helpers.
A future opt-in runtime must bind the current draft and ledger, and replay the
exact charged response before using any of these decisions for native Submit.
"""
from copy import deepcopy
import re

from asrs_incident_bounded_review import validate_response, other_indications


def normalize_incident_response(packet, response):
    """Only canonical numeric strings or unique exact source span hashes.

    The original response remains untouched. The immutable packet's full
    source catalogue defines the identity mapping. No guessing by order,
    reason text, missing fields, or the set of expected alternatives.
    Return (validated assessment, explicit edits), or (None, []).
    """
    checked = validate_response(packet, response)
    if checked is not None:
        return checked, []
    if (not isinstance(packet, dict) or not isinstance(response, dict)
            or packet.get("schema") not in {"bounded_incident_review_v3", "ranked_incident_review_v1"}
            or not isinstance(response.get("alternative_checks"), list)):
        return None, []
    spans = packet.get("source_indications")
    if not isinstance(spans, list) or not spans or any(not isinstance(s, dict) for s in spans):
        return None, []
    expected = set(other_indications(packet))
    copy = deepcopy(response)
    edits = []
    for index, check in enumerate(copy["alternative_checks"]):
        if not isinstance(check, dict):
            return None, []
        value = check.get("span_id")
        if type(value) is int:
            continue
        if not isinstance(value, str):
            return None, []
        if re.fullmatch(r"[1-9][0-9]{0,5}", value):
            resolved, form = int(value), "decimal_string"
        elif re.fullmatch(r"[0-9a-f]{64}", value):
            matches = [i for i, span in enumerate(spans, 1)
                       if span.get("source_span_sha256") == value]
            if len(matches) != 1:
                return None, []
            resolved, form = matches[0], "exact_unique_source_span_sha256"
        else:
            return None, []
        if resolved not in expected:
            return None, []
        check["span_id"] = resolved
        edits.append({"check_index": index, "form": form, "span_id": resolved})
    if not edits:
        return None, []
    checked = validate_response(packet, copy)
    if checked is None:
        return None, []
    return checked, edits


def strictly_qualified(gate):
    """Only a complete and unique program-validated B/M/L/X decision.

    This is not a validator for arbitrary caller-supplied claims. The gate
    must be recomputed from the actual scoped receipts at the stop boundary.
    Local certificates, semantic judgements, unresolved/conflicting rivals
    and malformed gates do not qualify for this particular no-review route.
    """
    if not isinstance(gate, dict):
        return False
    proposed = gate.get("proposed")
    conditions = gate.get("conditions")
    if not isinstance(proposed, str) or not proposed or not isinstance(conditions, dict):
        return False
    if any(not isinstance(c, dict) or set(c) != set("BMLX") or
           any(v not in {"supported", "unknown", "refuted", "conflict"} for v in c.values())
           for c in conditions.values()):
        return False
    return bool(gate.get("decision") == "accept"
                and gate.get("terminal_status") == "resolved_strict"
                and gate.get("qualification") == "strict_global_exclusion"
                and gate.get("eligible") == [proposed]
                and gate.get("local_bml_candidates") == [proposed]
                and [c for c, v in conditions.items() if all(x == "supported" for x in v.values())] == [proposed]
                and not any("conflict" in v.values() for v in conditions.values())
                and gate.get("next_action") is None
                and not any(gate.get(k) for k in ("material_rivals", "conflicting_candidates",
                          "unresolved_rivals", "unbound_known_rivals", "coverage_limits"))
                and all(k in gate for k in ("material_rivals", "conflicting_candidates",
                          "unresolved_rivals", "unbound_known_rivals", "coverage_limits")))


def review_requirement(gate, *, draft_fresh, review_state="pending"):
    """Offline recommendation, not permission to Submit.

    Do not waive review on stale evidence, a failed earlier review, or a
    weaker qualification. A future semantic reuse route must independently
    revalidate the charged comparison and its exact current draft.
    """
    if type(draft_fresh) is not bool or review_state not in {"pending", "matched", "rejected", "invalid", "changed"}:
        raise ValueError("Invalid adaptive review state")
    if review_state in {"rejected", "invalid", "changed"}:
        return "hold"
    if not draft_fresh:
        return "redraft"
    if not isinstance(gate, dict) or gate.get("decision") not in {"accept", "continue", "abstain"}:
        raise ValueError("Invalid adaptive review gate")
    if gate["decision"] != "accept":
        return "investigate" if gate["decision"] == "continue" else "hold"
    if review_state == "matched":
        return "reuse_matched_review"
    if strictly_qualified(gate):
        return "program_verified_no_review"
    return "review_required"
