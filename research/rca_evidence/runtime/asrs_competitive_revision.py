"""ASRS candidate revision over an already acquired, validated comparator.

The CDEA-only controller is untouched. This path runs only on an insufficient
submitted report for which the lead has no usable comparator. A supported
alternative is a redraft offer, not an accepted root cause. Do not shop across
multiple comparators or rerun a failed review on unchanged evidence.
"""
from comparison_opportunities import resource_comparisons
from performance_semantic_review import prepare_packet
from asrs_semantic_stop import packet_qualification

UNAVAILABLE={"application_identity_or_consistency_unverified",
             "code_identity_or_consistency_unverified",
             "no_implemented_semantic_comparator"}


def choose_ready_alternative(ledger,evaluated,proposed,gate,plan,lead_review,*,remaining_models,used):
    # One bounded corrective comparison per object/provider in a diagnosis.
    # A future fresh lead still follows the ordinary packet-bound review.
    if (type(remaining_models) is not int or remaining_models<3
            or gate.get("decision")!="abstain" or gate.get("terminal_status")!="stalled"
            or gate.get("acceptance_policy")!="observable_sufficient"
            or gate.get("material_rivals") or gate.get("conflicting_candidates")
            or gate.get("blocked_by")=="budget" or gate.get("next_action") is not None
            or not isinstance(plan,dict) or plan.get("selected") is not None):
        return None
    comp=gate.get("observable_competition")
    if (not isinstance(comp,dict) or comp.get("positive_or_unassessed_read_rivals")!=[]
            or comp.get("pending_discriminative_reads")!=[]):
        return None
    if lead_review is not None and (not isinstance(lead_review,dict)
            or lead_review.get("packet_id") is not None or lead_review.get("status") not in UNAVAILABLE):
        return None
    lead=next((c for c,_ in evaluated if c.identity==proposed),None)
    _,_,target=proposed.partition("@")
    if (lead is None or lead.scope!="snapshot" or not target.startswith("app/")
            or not target[4:] or lead.conditions["B"]!="supported"
            or any(v in {"conflict","refuted"} for v in lead.conditions.values())
            or all(lead.conditions[k]=="supported" for k in "BML")):
        return None
    ready=[]
    for candidate,info in evaluated:
        # Reuse the existing observation-conditioned comparator provider;
        # no rule from the submitted fault label to a replacement label.
        opportunities=list(resource_comparisons(ledger,[(candidate,info)],proposed,target[4:]))
        if not any(o.get("ready") for o in opportunities):
            continue
        packet=prepare_packet(ledger,candidate,info)["packet"]
        if packet is None:
            continue
        key=(target,"resource_code_comparator")
        if key in used:
            continue
        ready.append((key,candidate,info,packet))
    return ready[0] if len(ready)==1 else None


def revision_offer(ledger,selected,review,*,remaining_models):
    key,candidate,info,packet=selected
    if type(remaining_models) is not int or remaining_models<2:
        return None
    # Even a valid comparison only opens a new draft. The full native
    # candidate gate, current packet and numbered review remain mandatory.
    current=prepare_packet(ledger,candidate,info)["packet"]
    if current is None or current["packet_id"]!=packet["packet_id"]:
        return None
    qualified=packet_qualification(current,review)
    if not qualified["qualified"]:
        return None
    return {"candidate":candidate.identity,"packet_id":packet["packet_id"],
            "signal_ref":packet["signal"]["ref"],
            "source_refs":[s["ref"] for s in packet["sources"]],
            "comparative_verdict":review["comparative_verdict"],
            "scope":"bounded_alternative_comparison_not_causal_proof",
            "native_acceptance_authorized":False}
