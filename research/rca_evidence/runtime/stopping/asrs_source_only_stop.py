"""Terminal source-only diagnosis under observation limits.

A source-local model indication is not deployed execution or effect proof.
Do not change B/M/L/X, promote a draft to the official prediction, invent
competitors, or reopen an exhausted comparison.
"""
from hashlib import sha256

def terminal_source_inputs(ledger,candidate,info,gate,plan,reachability,*,strict_followups=()):
    """Check only deterministic terminal input obligations, before model review."""
    # A successful same-submit acquisition is not a reason to suppress an
    # explicitly non-accepting classification. Bind every follow-up to an
    # actual receipt, then revalidate the current packet below. Stale drafts
    # remain ineligible for native acceptance.
    if not isinstance(strict_followups,(tuple,list)):
        return None
    for followup in strict_followups:
        if not isinstance(followup,dict) or followup.get("status")!="read":
            return None
        receipt=followup.get("receipt")
        if (not isinstance(receipt,dict) or receipt not in ledger.entries
                or receipt.get("error") or receipt.get("status")=="error"):
            return None
    from code_semantic_review import prepare_packet
    if (info.get("validator")!="snapshot_code_defect_context"
            or gate.get("decision")!="abstain" or gate.get("terminal_status")!="stalled"
            or gate.get("acceptance_policy")!="observable_sufficient"
            or gate.get("proposed")!=candidate.identity
            or candidate.conditions.get("B")!="supported"
            or any(v in {"conflict","refuted"} for v in candidate.conditions.values())
            or gate.get("material_rivals") or gate.get("conflicting_candidates")
            or gate.get("next_action") is not None or gate.get("blocked_by") not in (None,"no_validated_action")
            or not isinstance(plan,dict) or plan.get("selected") is not None):
        return None
    competition=gate.get("observable_competition")
    if (not isinstance(competition,dict)
            or competition.get("positive_or_unassessed_read_rivals")!=[]
            or competition.get("pending_discriminative_reads")!=[]):
        return None
    if (not isinstance(reachability,dict)
            or reachability.get("state")!="declared_native_path_limit"
            or reachability.get("material_competition_pending") is not False
            or reachability.get("groups")!=[]):
        return None
    packet=prepare_packet(ledger,candidate,info,source_only=True)["packet"]
    return packet

def terminal_source_assessment(ledger,candidate,info,gate,plan,review,reachability,*,strict_followups=()):
    if not isinstance(review,dict) or review.get("status")!="structurally_valid_source_hypothesis":
        return None
    packet=terminal_source_inputs(ledger,candidate,info,gate,plan,reachability,strict_followups=strict_followups)
    if (packet is None or packet["packet_id"]!=review.get("packet_id")
            or review.get("comparative_verdict")!="undetermined"
            or review.get("selected_cause") is not None or review.get("effect_ref") is not None
            or review.get("effect_id") is not None
            or review.get("native_acceptance_authorized") is not False
            or review.get("scope")!="model_judgment_not_independent_causal_proof"
            or review.get("reviewed_source_count")!=len(packet["sources"])
            or review.get("unknown_source_count")!=0):
        return None
    sources={s["ref"]:s for s in packet["sources"]}
    from asrs_code_defect import CAUSES
    indications=review.get("code_indications")
    if not isinstance(indications,list):
        return None
    seen=set()
    for row in indications:
        if not isinstance(row,dict):
            return None
        ref,start,end=(row.get(k) for k in ("ref","line_start","line_end"))
        if (type(ref) is not int or ref not in sources
                or type(start) is not int or type(end) is not int
                or not 1<=start<=end<=len(sources[ref]["lines"])
                or not isinstance(row.get("cause"),str) or row["cause"] not in CAUSES
                or (ref, row["cause"]) in seen):
            return None
        quote="\n".join(line[1] for line in sources[ref]["lines"][start-1:end])
        if not quote.strip() or sha256(quote.encode()).hexdigest()!=row.get("source_span_sha256"):
            return None
        seen.add((ref, row["cause"]))
    cause=candidate.identity.partition("@")[0]
    causes=sorted({r["cause"] for r in indications})
    if causes==[cause]:
        grade="source_consistent_effect_unverified"
    elif cause in causes:
        grade="source_multiple_mechanisms_effect_unverified"
    elif causes:
        grade="source_disagreement_effect_unverified"
    else:
        grade="source_mechanism_unidentified"
    return {"grade":grade,"candidate":candidate.identity,"packet_id":packet["packet_id"],
            "source_indications":indications,"indicated_causes":causes,
            "conditions":dict(candidate.conditions),"stop_reason":"current_validated_effect_path_exhausted",
            "scope":"displayed_source_model_indication_not_deployed_causal_proof",
            "native_acceptance_authorized":False,"official_outcome":"abstain"}
