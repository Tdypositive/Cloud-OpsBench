"""Receipt-grounded diagnostic feedback, not a correctness or stopping score."""
from itertools import combinations

POLICY = "receipt_diagnostic_effect_v1"


def comparable_pairs(questions):
    """Compare independent local verdicts only within the same validated scope.

    Two same-scope mechanisms can coexist. A local contrast is not mutual
    exclusion, a complete rival universe, or an ordering of final answers.
    """
    rows = {}
    for (a, qa), (b, qb) in combinations(sorted(questions.items()), 2):
        scope = qa.get("scope")
        if not scope or scope != qb.get("scope"):
            continue
        ca, cb = qa["conditions"], qb["conditions"]
        if ca["B"]["verdict"] != "supported" or cb["B"]["verdict"] != "supported":
            continue
        contrasts = []
        for k in "ML":
            fa, fb = ca[k], cb[k]
            if {fa["verdict"], fb["verdict"]} == {"supported", "refuted"}:
                sa, sb = (a, b) if fa["verdict"] == "supported" else (b, a)
                pos, neg = (fa, fb) if sa == a else (fb, fa)
                if pos["positive"] and neg["negative"]:
                    contrasts.append(dict(condition=k, supported=sa, refuted=sb,
                        positive_refs=pos["positive"], negative_refs=neg["negative"]))
        rows[(a,b)] = dict(candidates=[a,b], scope=scope, contrasts=contrasts,
                           status="local_contrast" if contrasts else "no_verified_local_contrast")
    return list(rows.values())


def _contrast_keys(pairs):
    return {(tuple(p["candidates"]), tuple(c[k] for k in ("condition","supported","refuted"))):
            c for p in pairs for c in p["contrasts"]}


def receipt_effect(previous, questions, progress, ref, fresh, status):
    """Separate change detection from attribution to the newly returned receipt."""
    prior = previous.get("Q", {})
    attributed, indirect, conflicts, lost = [], [], [], []
    for h,k,old,new in progress["changes"]:
        row = dict(candidate=h,condition=k,before=old,after=new)
        finding = questions.get(h,{}).get("conditions",{}).get(k,{})
        if new == "conflict":
            conflicts.append(dict(row, current_ref_bound=fresh and ref in
                (finding.get("positive",[])+finding.get("negative",[])+finding.get("source_conflicts",[]))))
        elif new in ("supported","refuted"):
            polarity = "positive" if new == "supported" else "negative"
            refs = finding.get(polarity,[])
            if fresh and ref in refs:
                attributed.append(dict(row, refs=refs))
            else:
                indirect.append(dict(row, refs=refs))
        elif old in ("supported","refuted","conflict"):
            lost.append(row)
    before = _contrast_keys(comparable_pairs(prior))
    after = _contrast_keys(comparable_pairs(questions))
    new_contrasts = [dict(after[k],candidates=list(k[0]),
                          current_ref_bound=fresh and ref in
                          (after[k]["positive_refs"]+after[k]["negative_refs"]))
                     for k in sorted(after.keys()-before.keys())]
    lost_contrasts = [dict(before[k],candidates=list(k[0])) for k in sorted(before.keys()-after.keys())]
    if status != "observed":
        outcome = "unavailable"
    elif not fresh:
        outcome = "repeat"
    elif any(x["current_ref_bound"] for x in conflicts):
        outcome = "receipt_bound_conflict"
    elif any(x["current_ref_bound"] for x in new_contrasts):
        outcome = "receipt_bound_local_contrast"
    elif any(x["condition"] in "MLX" for x in attributed):
        outcome = "receipt_bound_key_verdict"
    elif attributed:
        outcome = "receipt_bound_object_verdict"
    elif indirect or conflicts or lost or new_contrasts or lost_contrasts:
        outcome = "other_verdict_or_contrast_change"
    elif progress["added"] or progress["removed"] or progress["relation_change"]:
        outcome = "candidate_or_relation_change"
    elif progress["source_delta"] or progress["changed_goals"]:
        outcome = "comparison_input_change"
    else:
        outcome = "no_tracked_diagnostic_effect"
    return dict(policy=POLICY, outcome=outcome, receipt=ref,
                attributed=attributed, indirect=indirect, conflicts=conflicts, lost=lost,
                new_local_contrasts=new_contrasts,lost_local_contrasts=lost_contrasts)


def attach_action_feedback(record, ledger):
    """Bind actual effect to one automatic read, not later model reasoning.

    Existing declared tests name condition types, not necessarily candidate
    identities. A type match is NOT proof the intended candidate was resolved.
    """
    if not hasattr(ledger,"actions"):
        return
    receipt=(record.get("read") or {}).get("receipt")
    if not receipt:
        return
    matches=[a for a in ledger.actions if a["ref"]==receipt["step"]]
    if len(matches)!=1:
        raise ValueError("Unbound action effect")
    effect=matches[0]["effect"]
    declared=set(record.get("selected_basis",{}).get("declared_tests",[]))
    matched=sorted(declared & {x["condition"] for x in effect["attributed"]})
    intended={(x["candidate"],x["condition"]) for x in record.get("selected_basis",{}).get("candidate_obligations",[])}
    actual={(x["candidate"],x["condition"]) for x in effect["attributed"] if "candidate" in x}
    record["actual_diagnostic_effect"]=dict(effect=effect,
        declared_candidate_matches=[dict(candidate=h,condition=k) for h,k in sorted(intended & actual)],
        declared_condition_type_matches=matched,
        declaration_scope="condition_type_only_not_candidate_resolution",
        comparison_is_not_exclusion=True)
    if hasattr(ledger,"entries"):
        record["observation_contract"]=observation_contract(record,ledger,effect)


def observation_contract(record, ledger, effect):
    """Reconcile a returned receipt against its original scoped declaration.

    Direct potential, verified local state change and a prerequisite actually
    used by a later admitted read are different events. No result from this
    audit selects an action, asserts complete coverage, or permits stopping.
    """
    basis=record.get("selected_basis",{})
    kinds=basis.get("cdea_read_capability_kinds",())
    role=basis.get("role")
    declared=("direct" if "direct_discriminator" in kinds else
              "prerequisite_or_conditional_input" if ("prerequisite_context" in kinds or
                 role in {"conditional_comparison_input","scoped_template_prerequisite"}) else
              "context_or_untyped")
    read=record.get("read") or {}
    receipt=read.get("receipt") or {}
    ref=receipt.get("step")
    outcome=dict(declaration=declared,receipt_ref=ref,scope_matches=[],
         outcome="receipt_not_bound",basis_status="unverified",
         batch_or_successor_requires_re_admission=(
             declared=="prerequisite_or_conditional_input" or
             any(c["batch_members"]>1 for c in basis.get("scoped_capabilities",()))),
         stop_rank_or_exclusion_authority=False)
    entries=ledger.entries
    matches=[i for i,e in enumerate(entries) if e["step"]==ref]
    if (read.get("status")!="read" or len(matches)!=1 or entries[matches[0]]!=receipt
            or read.get("action")!={"tool":receipt["tool"],"arguments":receipt["args"]}
            or effect.get("receipt")!=ref):
        return outcome
    if receipt.get("error") or receipt.get("status")!="observed":
        return dict(outcome,outcome="return_unavailable")
    prior={e["step"] for e in entries[:matches[0]] if e["status"]=="observed" and not e.get("error")}
    anchors=set(basis.get("basis_refs",()))
    required=basis.get("prerequisite_receipt",record.get("prerequisite_receipt"))
    if not anchors or not anchors<=prior or (required is not None and required not in anchors):
        return dict(outcome,outcome="basis_not_observed_before_action")
    outcome["basis_status"]="observed_before_action"
    if effect["outcome"]=="repeat":
        return dict(outcome,outcome="repeat_not_progress")
    if effect["outcome"]=="receipt_bound_conflict":
        return dict(outcome,outcome="receipt_bound_conflict_not_progress")
    if declared!="direct":
        return dict(outcome,outcome="usable_input_not_declared_direct")
    current=getattr(ledger,"state",{}).get("Q",{})
    attributed={(a["candidate"],a["condition"]):a for a in effect["attributed"]}
    for cap in basis.get("scoped_capabilities",()):
        if cap["kind"]!="direct_discriminator" or cap["batch_members"]!=1 or cap["condition"] not in {"M","L"}:
            continue
        cap_refs=set(cap["basis_refs"])
        if not cap_refs or not cap_refs<=anchors:
            continue
        candidate,axis=cap["candidate"],cap["condition"]
        change=attributed.get((candidate,axis))
        actual=current.get(candidate,{})
        conditions=actual.get("conditions",{})
        finding=conditions.get(axis,{})
        if (not change or not cap["scope"] or tuple(actual.get("scope") or ())!=tuple(cap["scope"])
                or actual.get("validator")!=cap["validator"] or not cap["predicate"]
                or conditions.get("B",{}).get("verdict")!="supported"
                or any(f.get("verdict")=="conflict" or f.get("source_conflicts") for f in conditions.values())
                or finding.get("verdict")!=change["after"] or ref not in change["refs"]
                or ref not in finding.get("positive" if change["after"]=="supported" else "negative",())):
            continue
        outcome["scope_matches"].append(dict(scope=cap["scope"],validator=cap["validator"],
                    predicate=cap["predicate"],candidate=candidate,condition=axis,
                    verdict=change["after"],basis_refs=cap["basis_refs"]))
    return dict(outcome,outcome=("receipt_bound_declared_local_axis_change" if outcome["scope_matches"]
                                 else "usable_return_no_declared_local_axis_change"))


def contribution(effect, dependent_refs=()):
    """Observed receipt credit, not the utility of the unobserved alternative.

    A prerequisite counts only after a dependent dispatch is witnessed.
    Changing another field or learning nothing measurable does not imply
    that the read was a duplicate. Refuting X is not refuting the mechanism.
    """
    kinds = set()
    if effect["outcome"] in {"repeat", "unavailable"}:
        kinds.add(effect["outcome"])
    else:
        for row in effect["attributed"]:
            if row["condition"] == "B" and row["after"] == "supported":
                kinds.add("object_binding")
            else:
                kinds.add("support" if row["after"] == "supported" else "refute")
            if row["before"] == "conflict":
                kinds.add("conflict_resolved")
        if any(r["current_ref_bound"] for r in effect["conflicts"]):
            kinds.add("conflict_detected")
        if any(r["current_ref_bound"] for r in effect["new_local_contrasts"]):
            kinds.add("local_contrast")
        if dependent_refs:
            kinds.add("prerequisite_used")
    return dict(kinds=sorted(kinds) or ["no_measured_effect"],
                dependent_refs=sorted(dependent_refs))
