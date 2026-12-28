"""Experimental observable-semantic stop qualification (shadow only).

Separate a comparative decision under the benchmark's observation boundary
from independent causal proof. The native B/M/L/X findings and official
acceptance policy remain untouched. A positive shadow qualification would
permit an ordinary fresh-draft review in a future experimental arm, not
authorize a native Submit. No label access or provider dispatch.
"""
from performance_semantic_review import digest, prepare_packet


def packet_qualification(packet, review):
    """Necessary local comparative evidence, NOT complete runtime qualification."""
    reasons=[]
    if (not isinstance(packet,dict) or not isinstance(review,dict)
            or packet.get("packet_id")!=digest({k:v for k,v in packet.items() if k!="packet_id"})
            or review.get("packet_id")!=packet.get("packet_id")):
        return {"qualified":False,"reasons":["unbound_or_stale_review"]}
    refs={s["ref"] for s in packet.get("sources",[])}
    if not refs:
        reasons.append("no_displayed_source_review")
    if (review.get("status")!="structurally_valid_semantic_assessment"
            or review.get("scope")!="model_judgment_not_independent_causal_proof"
            or review.get("native_acceptance_authorized") is not False):
        reasons.append("global_assessment_unvalidated")
    if review.get("comparative_verdict")!="resource_pressure_more_supported":
        reasons.append("resource_pressure_not_comparatively_supported")
    if (review.get("reviewed_source_count")!=len(refs)
            or review.get("unknown_source_count")!=0):
        reasons.append("incomplete_or_unknown_source_assessment")
    if review.get("code_indication_refs"):
        reasons.append("positive_competing_code_indication")
    partial=review.get("local_source_evidence")
    if partial is not None and (partial.get("code_indications") or partial.get("unreviewed_source_count")
                                or partial.get("resource_claim_conflicts_with_local_indication")):
        reasons.append("unresolved_partial_evidence")
    if (not packet.get("signal",{}).get("latency_increases")
            or packet["signal"].get("ref") not in packet.get("binding_refs",[])
            or len(set(packet.get("binding_refs",[])))<2):
        reasons.append("aggregate_signal_or_independent_object_binding_unverified")
    context=packet.get("optional_context",{})
    if context.get("conflicting_requests_withheld") or context.get("additional_observations_omitted"):
        reasons.append("observed_context_conflict_or_truncation")
    return {"qualified":not reasons,"reasons":reasons,
            "scope":"observed_comparative_support_not_causal_proof"}


def assess_semantic_stop(ledger, candidate, info, gate, plan, review, *, draft_fresh, remaining_models=None, selective=False):
    """Report a counterfactual review offer only after native checks stall."""
    result={"policy":"observable_semantic_assisted_shadow_v1","candidate":candidate.identity,
            "native_acceptance_authorized":False,"decision":"retain_native_abstention",
            "qualification":"none","reasons":[],"required_next_action":None,
            "causal_conditions":{k:str(v.value) if hasattr(v,"value") else str(v)
                                 for k,v in candidate.conditions.items()}}
    qualification="observable_semantic_comparison_not_global_exclusion"
    if info.get("validator")=="snapshot_code_defect_context":
        from code_semantic_review import prepare_packet as prepare_code,packet_qualification as qualify_code,QUALIFICATION
        packet=prepare_code(ledger,candidate,info)["packet"]
        local=qualify_code(packet,review,candidate)
        qualification=QUALIFICATION
    else:
        packet=prepare_packet(ledger,candidate,info)["packet"]
        local=packet_qualification(packet,review)
    result["packet_qualification"]=local
    reasons=list(local["reasons"])
    if (gate.get("decision")!="abstain" or gate.get("terminal_status")!="stalled"
            or gate.get("acceptance_policy")!="observable_sufficient"):
        reasons.append("native_gate_not_stalled_observable")
    if (candidate.conditions["B"]!="supported" or
            any(v in {"conflict","refuted"} for v in candidate.conditions.values())):
        reasons.append("native_identity_or_consistency_unverified")
    if gate.get("material_rivals") or gate.get("conflicting_candidates"):
        reasons.append("native_material_rival_or_conflict")
    competition=gate.get("observable_competition")
    if (not isinstance(competition,dict) or "positive_or_unassessed_read_rivals" not in competition
            or "pending_discriminative_reads" not in competition
            or competition["positive_or_unassessed_read_rivals"] or competition["pending_discriminative_reads"]):
        reasons.append("native_competition_unresolved_or_unverified")
    if (not isinstance(plan,dict) or plan.get("selected") is not None
            or gate.get("next_action") is not None or gate.get("blocked_by") not in (None,"no_validated_action")):
        reasons.append("native_read_or_unverified_gate")
    if selective and draft_fresh and not reasons:
        from asrs_selective import can_reuse
        offer=dict(result,decision="eligible_for_experimental_review",qualification=qualification)
        if can_reuse(gate,offer,review):
            return dict(offer,required_next_action="reuse_validated_comparison",minimum_model_calls=0)
    required=1 if draft_fresh else 2
    result["reasons"]=sorted(set(reasons))
    if not reasons:
        refs = set(packet.get("binding_refs", ()))
        refs.add(packet.get("signal", {}).get("ref"))
        for rows in (packet.get("sources", ()), packet.get("effects", ()),
                     packet.get("optional_context", {}).get("observations", ())):
            refs.update(row.get("ref") for row in rows)
        result.update(decision="eligible_for_experimental_review",qualification=qualification,
                      required_next_action="numbered_review" if draft_fresh else "redraft_then_numbered_review",
                      minimum_model_calls=required,
                      review_basis_refs=sorted(r for r in refs if type(r) is int and r != 0))
    return result


def code_redraft_offer(ledger, candidate, info, gate, plan, review, *, remaining_models=None, used_packets):
    """Offer a candidate-blind comparator's alternative for redrafting only.

    No causal finding is promoted; a fresh draft must pass the ordinary
    gate and numbered review. Never repeat an offer for an unchanged packet.
    """
    if (info.get("validator")!="snapshot_code_defect_context" or not isinstance(review,dict)
            or any(v in {"conflict","refuted"} for v in candidate.conditions.values())):
        return None
    from code_semantic_review import CAUSES,prepare_packet
    from asrs_code_defect import code_conditions
    cause,sep,target=candidate.identity.partition("@")
    selected=review.get("selected_cause")
    if (cause not in CAUSES or not sep or not target.startswith("app/")
            or not isinstance(selected,str) or selected not in CAUSES or selected==cause):
        return None
    packet=prepare_packet(ledger,candidate,info)["packet"]
    if packet is None or packet["packet_id"] in used_packets:
        return None
    other,detail=code_conditions(ledger,{"root_cause":selected,"fault_object":target},observable=True)
    other_packet=prepare_packet(ledger,other,detail)["packet"]
    if other_packet is None or other_packet["packet_id"]!=packet["packet_id"]:
        return None
    check=assess_semantic_stop(ledger,other,detail,gate,plan,review,
        draft_fresh=False)
    if check["decision"]!="eligible_for_experimental_review":
        return None
    return {"candidate":other.identity,"packet_id":packet["packet_id"],
            "source_indications":review["code_indications"],"effect_ref":review["effect_ref"],
            "scope":"comparative_model_judgment_not_causal_proof","native_acceptance_authorized":False}


def cross_family_redraft_offer(ledger, candidate, info, gate, plan, review, *, remaining_models=None, used_versions):
    """Route comparative disagreement back to the agent, not to acceptance.

    CPU review can identify code indications but cannot name a code defect.
    A code review's other_more_supported verdict cannot identify CPU pressure.
    In the reverse direction require a separately observed CPU/latency signal.
    Neither direction credits M/L/X or selects a replacement diagnosis.
    """
    from native_stop_recovery import evidence_version
    from asrs_code_defect import CAUSES
    cause,sep,target=candidate.identity.partition("@")
    if (not sep or not target.startswith("app/") or not target[4:]
            or candidate.conditions["B"]!="supported"
            or any(v in {"conflict","refuted"} for v in candidate.conditions.values())
            or not isinstance(review,dict) or review.get("native_acceptance_authorized") is not False
            or review.get("scope")!="model_judgment_not_independent_causal_proof"
            or gate.get("decision")!="abstain" or gate.get("terminal_status")!="stalled"
            or gate.get("acceptance_policy")!="observable_sufficient"
            or gate.get("material_rivals") or gate.get("conflicting_candidates")
            or gate.get("next_action") is not None or gate.get("blocked_by") not in (None,"no_validated_action")
            or not isinstance(plan,dict) or plan.get("selected") is not None):
        return None
    competition=gate.get("observable_competition")
    if (not isinstance(competition,dict)
            or competition.get("positive_or_unassessed_read_rivals")!=[]
            or competition.get("pending_discriminative_reads")!=[]):
        return None
    version=(target,evidence_version(ledger))
    if version in used_versions:
        return None
    if cause=="pod_cpu_overload" and info.get("validator")=="snapshot_performance_context":
        packet=prepare_packet(ledger,candidate,info)["packet"]
        if (packet is None or review.get("packet_id")!=packet["packet_id"]
                or review.get("status")!="structurally_valid_semantic_assessment"
                or review.get("comparative_verdict")!="code_mechanism_indicated"
                or review.get("reviewed_source_count")!=len(packet["sources"])
                or review.get("unknown_source_count")!=0):
            return None
        refs=review.get("code_indication_refs")
        partial=review.get("local_source_evidence") or {}
        locations=partial.get("code_indications") or []
        if (not isinstance(refs,list) or not refs or not isinstance(locations,list)
                or partial.get("unreviewed_source_count")!=0
                or partial.get("resource_claim_conflicts_with_local_indication")
                or {r["ref"] for r in locations}!=set(refs)):
            return None
        sources={s["ref"]:s for s in packet["sources"]}
        if any(r["ref"] not in sources or not 1<=r["line_start"]<=r["line_end"]<=len(sources[r["ref"]]["text"].splitlines())
               for r in locations):
            return None
        context=packet["optional_context"]
        if context["conflicting_requests_withheld"] or context["additional_observations_omitted"]:
            return None
        detail={"reconsider_family":"application_code_defect","source_indications":locations,
                "observed_signal_ref":packet["signal"]["ref"],
                "reason":"A code mechanism is indicated; the comparison does not identify a specific code fault type."}
    elif cause in CAUSES and info.get("validator")=="snapshot_code_defect_context":
        from code_semantic_review import prepare_packet as prepare_code
        from asrs_performance import performance_conditions
        packet=prepare_code(ledger,candidate,info)["packet"]
        if (packet is None or review.get("packet_id")!=packet["packet_id"]
                or review.get("status")!="structurally_valid_code_assessment"
                or review.get("comparative_verdict")!="other_more_supported"
                or review.get("selected_cause") is not None or review.get("code_indications")!=[]
                or review.get("reviewed_source_count")!=len(packet["sources"])
                or review.get("unknown_source_count")!=0):
            return None
        other,other_info=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":target},observable=True)
        cpu=prepare_packet(ledger,other,other_info)["packet"]
        if cpu is None or cpu["optional_context"]["conflicting_requests_withheld"] or cpu["optional_context"]["additional_observations_omitted"]:
            return None
        detail={"reconsider_family":"resource_pressure_or_other","source_refs":[s["ref"] for s in packet["sources"]],
                "observed_signal_ref":cpu["signal"]["ref"],
                "reason":"The code comparison favors an unspecified alternative; observed CPU/latency warrants reconsideration, not a CPU diagnosis."}
    else:
        return None
    return version,dict(detail,object=target,packet_id=packet["packet_id"],
                        scope="comparative_disagreement_not_causal_proof",native_acceptance_authorized=False)
