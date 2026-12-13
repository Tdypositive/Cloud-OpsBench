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
