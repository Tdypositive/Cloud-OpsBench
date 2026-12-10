"""ASRS-only classification and bounded recovery of material diagnostic gaps.

Do not change CDEA's ordinary acquisition policy, native conditions, or the
acceptance gate. A semantic assessment is a model judgment, not independent
causal evidence. Content identities below govern recovery, never review
provenance or acceptance.
"""
from hashlib import sha256
import json

def _digest(x):
    return sha256(json.dumps(x,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

def comparison_content(packet):
    """Ignore program-assigned receipt IDs only for material progress checks."""
    if packet is None:
        return None
    def clean(row):
        return {k:v for k,v in row.items() if k not in {"ref","id"}}
    body={k:v for k,v in packet.items() if k not in {"packet_id","binding_refs","listing_refs",
                                                  "sources","effects","signal","optional_context"}}
    body["sources"]=sorted(_digest(clean(s)) for s in packet.get("sources",[]))
    body["effects"]=sorted(set(_digest(clean(e)) for e in packet.get("effects",[])))
    if "signal" in packet:
        body["signal"]=clean(packet["signal"])
    if "optional_context" in packet:
        context=packet["optional_context"]
        body["optional_context"]={k:v for k,v in context.items() if k!="observations"}
        body["optional_context"]["observations"]=sorted(set(_digest(clean(r)) for r in context["observations"]))
    return _digest(body)

def competition_pending(gate):
    comp=gate.get("observable_competition")
    return (bool(gate.get("material_rivals") or gate.get("conflicting_candidates"))
            or not isinstance(comp,dict) or comp.get("positive_or_unassessed_read_rivals")!=[]
            or comp.get("pending_discriminative_reads")!=[])

def code_discrimination(ledger,candidate,info,review,gate,plan,*,remaining_models,used):
    """A fully reviewed concrete source indication but uncertain effect link.

    Admit only previously unattempted inputs of the existing code effect
    parser; one recovery episode per remaining set of scoped channels, not
    a repeated same-packet model request. Each actual attempted channel
    reduces this finite set; unrelated receipts cannot reopen it. No
    authority to accept or to infer a negative effect.
    """
    if (info.get("validator")!="snapshot_code_defect_context"
            or gate.get("decision")!="abstain" or gate.get("terminal_status")!="stalled"
            or gate.get("acceptance_policy")!="observable_sufficient"
            or competition_pending(gate) or gate.get("next_action") is not None
            or gate.get("blocked_by")=="budget" or plan.get("selected") is not None
            or type(remaining_models) is not int or remaining_models<3
            or candidate.conditions["B"]!="supported"
            or any(v in {"conflict","refuted"} for v in candidate.conditions.values())
            or not isinstance(review,dict) or review.get("status")!="structurally_valid_code_assessment"
            or review.get("comparative_verdict")!="undetermined"
            or review.get("native_acceptance_authorized") is not False
            or review.get("scope")!="model_judgment_not_independent_causal_proof"):
        return None
    from code_semantic_review import prepare_packet
    from asrs_scheduling import check
    packet=prepare_packet(ledger,candidate,info)["packet"]
    if packet is None or packet["packet_id"]!=review.get("packet_id"):
        return None
    cause=candidate.identity.partition("@")[0]
    indications=review.get("code_indications") or []
    if (review.get("reviewed_source_count")!=len(packet["sources"])
            or review.get("unknown_source_count")!=0 or not indications
            or any(i.get("cause")!=cause for i in indications)):
        return None
    app=packet["app"]
    anchors=[e["ref"] for e in packet["effects"] if e["effect_eligible"]]
    if not anchors:
        return None
    channels=[("GetAlerts",{})]
    if ledger.namespace:
        channels.extend((tool,{"namespace":ledger.namespace,"service_name":app})
                        for tool in ("GetErrorLogs","GetRecentLogs"))
    offers=[]
    for tool,args in channels:
        if any(e["tool"]==tool and (tool=="GetAlerts" or
                    (e["args"].get("namespace")==ledger.namespace and e["args"].get("service_name")==app))
                    for e in ledger.entries):
            continue
        offers.append(check(tool,args,min(anchors),
            "An unused scoped effect channel may clarify the connection between the indicated source operation and observed abnormality.",
            "An empty or inconclusive return does not refute the mechanism or establish comparative superiority."))
    if not offers:
        return None
    # A continuation offer is not evidence that the model attempted every
    # channel. Reserve the current finite frontier rather than exhausting
    # the entire app. Reopen only after an actual scoped read shrinks it.
    # The stop controller separately guards observed evidence version,
    # budget, admission and packet freshness before another continuation.
    from observation_helpers import action_key
    key=("code_effect_discrimination",app,tuple(sorted(
        action_key(o["tool"],o["arguments"]) for o in offers)))
    if key in used:
        return None
    return key,packet,offers

def classify(candidate,info,gate,review,reachability):
    """An explicit diagnostic obstacle, not a new acceptance policy."""
    conditions=candidate.conditions if candidate is not None else {}
    review=review or {}
    status=review.get("status")
    if "conflict" in conditions.values() or gate.get("conflicting_candidates"):
        kind="evidence_conflict"
    elif "refuted" in conditions.values():
        kind="candidate_refuted"
    elif not conditions:
        kind="candidate_not_evaluated"
    elif conditions.get("B")!="supported":
        kind="identity_missing"
    elif competition_pending(gate):
        kind="competition_unresolved"
    elif status in {"structurally_valid_code_assessment","structurally_valid_semantic_assessment"}:
        kind=("semantic_uncertainty" if review.get("comparative_verdict")=="undetermined"
              else "semantic_candidate_disagreement_or_other_obligation")
    elif status in {"semantic_review_invalid_response","semantic_review_incomplete_response",
                    "semantic_review_provider_failure","semantic_review_evidence_changed"}:
        kind="review_unavailable_or_invalid"
    elif status in {"displayed_source_scope_incomplete","no_positive_scoped_effect",
                    "same_window_cpu_latency_unverified"}:
        kind="comparison_input_missing"
    elif status=="structurally_valid_source_hypothesis":
        kind="comparison_effect_missing"
    elif any(g["kind"]=="same_object_reconsideration" for g in reachability.get("groups",[])):
        kind="alternative_comparison_available"
    elif reachability.get("state")=="reachable":
        kind="native_evidence_gap"
    else:
        kind="observation_or_comparator_limit"
    return {"kind":kind,"conditions":dict(conditions),"review_status":status,
            "comparative_verdict":review.get("comparative_verdict"),
            "reachability":reachability.get("state"),
            "native_acceptance_authorized":False}

def zero_read_reconsideration_key(ledger,evaluated,proposed,report):
    """Do not reopen identical ready comparisons because unrelated reads arrived."""
    reachable=[g for g in report.get("groups",[]) if g["state"]=="reachable"]
    if not reachable or any(g["kind"]!="same_object_reconsideration" or g["minimum_tools"]!=0
                            for g in reachable):
        return None
    from comparison_opportunities import resource_comparisons
    from performance_semantic_review import prepare_packet
    target=proposed.partition("@")[2]
    if not target.startswith("app/"):
        return None
    contents=[]
    for c,i in evaluated:
        if any(o.get("ready") for o in resource_comparisons(ledger,[(c,i)],proposed,target[4:])):
            packet=prepare_packet(ledger,c,i)["packet"]
            if packet is not None:
                contents.append(comparison_content(packet))
    return (target,tuple(sorted(set(contents)))) if contents else None
