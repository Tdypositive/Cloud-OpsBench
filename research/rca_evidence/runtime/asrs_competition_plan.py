"""Bounded competing-hypothesis investigation; never establishes coverage.

Only validator-produced scope keys and admitted observations may link rivals.
Local refutation is diagnostic information, not an exhaustive X certificate.
"""
import json

from cdea_actions import select_check, validated_arguments


def rival_read_set(details, *, graded=False):
    """Prefer local missing evidence; only then investigate capture context."""
    checks = details.get("next_checks", [])
    if checks:
        return checks, bool(details.get("all_next_checks_required")), "local_condition"
    if graded and details.get("graded_binding_next_checks"):
        return details["graded_binding_next_checks"], False, "identity_discovery"
    if graded and details.get("graded_competition_next_checks"):
        return (details["graded_competition_next_checks"],
                bool(details.get("graded_competition_all_required")), "capture_context_only")
    return details.get("competition_next_checks", []), False, "capture_context_only"


def has_material_indication(candidate, details):
    """Observed mechanism/effect or explicit validator indication, not identity alone."""
    return (any(candidate.conditions[k] == "supported" for k in "ML")
            or bool(details.get("material_observation")))


def material_rival_reads(evaluated, candidate, registry, ledger, attempted, remaining, eligible, *, lead_info=None, material_only=False):
    """Consider additional evidence-backed rivals outside the static family.

    They are competing attribution candidates, not proven same-effect rivals.
    Only existing local-condition reads are admitted; no new target guesses.
    """
    from asrs_relations import assess_relation, Obligation
    rows = []
    for rival, details in evaluated:
        if rival.identity == candidate.identity or rival.scope != candidate.scope or rival.identity in eligible:
            continue
        local = {k: rival.conditions[k] for k in "BML"}
        relation = assess_relation(candidate,lead_info or {},rival,details)
        material = (relation.obligation==Obligation.BLOCKING
                    and "unknown" in local.values()
                    and relation.reason!="conflicting_evidence")
        draft = details.get("candidate_source") == "draft" and "unknown" in local.values()
        if material_only:
            # A top-k draft alone is not an observed competing mechanism.
            # Keep an explicit material indication even before full binding.
            material = ("unknown" in local.values() and
                        has_material_indication(rival, details))
            draft = False
        if (not (material or draft) or any(v in {"refuted","conflict"} for v in local.values())
                or rival.conditions["X"] == "conflict"):
            continue
        offers = details.get("next_checks", [])
        together = bool(details.get("all_next_checks_required"))
        if not offers and details.get("graded_binding_next_checks"):
            offers, together = details["graded_binding_next_checks"], False
        keys, rejected = set(), 0
        for offer in offers:
            _, admitted = select_check([offer], ledger, registry)
            if not admitted:
                rejected += 1
                continue
            wire = admitted[0]
            args = validated_arguments(wire["tool"], wire["arguments"], registry, ledger.namespace)
            if args is None:
                rejected += 1
                continue
            key = json.dumps([wire["tool"], args], sort_keys=True)
            if key in attempted:
                rejected += 1
                continue
            keys.add(key)
        cost = (len(keys) if together else 1) if keys and (not together or not rejected) else None
        available = cost is not None and cost <= remaining
        rows.append({"candidate": rival.identity, "cause": rival.identity.split("@", 1)[0],
                     "local_conditions": local, "scope_key": details.get("competition_scope_key"),
                     "state": "unknown_current_read_available" if available else
                              "unknown_budget_blocked" if cost is not None else "unknown_no_admitted_batch",
                     "nominal_reads_to_batch": cost,
                     "read_scope": "material_candidate_local_link_test" if material else "draft_candidate_discriminating_check",
                     "offered": len(offers), "admitted_distinct_reads": len(keys),
                     "rejected_offers": rejected,
                     "required_together": together})
    return rows


def competition_gaps(evaluated, proposed, ledger, registry, attempted, remaining, *, include_material=False, include_capture_context=False, material_only=False):
    lead = next(((c, info) for c, info in evaluated if c.identity == proposed), None)
    report = {"scope": "bounded_known_rivals_not_exhaustive_exclusion",
              "proposed": proposed, "eligible_rivals": [], "rivals": [],
              "coverage": "unverified", "coverage_read_available": False,
              "coverage_limits": [], "active": False}
    if material_only:
        report["investigation_policy"] = "observed_material_indications_only"
    if lead is None:
        report["reason"] = "lead_not_evaluated"
        return report
    candidate, info = lead
    scope = info.get("competition_scope_key")
    expected = set(info.get("known_rival_causes", []))
    report.update(coverage=info.get("coverage", "unverified"),
                  coverage_limits=info.get("coverage_limits", []),
                  scope_key=scope, known_rival_causes=sorted(expected))
    if (candidate.scope != "snapshot" or
            not all(candidate.conditions[k] == "supported" for k in "BML")
            or candidate.conditions["X"] != "unknown"):
        # A partial but independently bound lead can already have a
        # material competitor. Do not require a completed BML proof before
        # assessing these actual positive indications. Keep full-X mode
        # disabled: lead obligations remain in the ordinary planner.
        if (include_material and material_only and candidate.scope == "snapshot"
                and candidate.conditions["B"] == "supported"
                and candidate.conditions["X"] == "unknown"
                and all(candidate.conditions[k] in {"supported","unknown"} for k in "BML")
                and any(candidate.conditions[k] == "unknown" for k in "ML")):
            rows = material_rival_reads(evaluated,candidate,registry,ledger,
                set(attempted),remaining,set(),lead_info=info,material_only=True)
            report.update(partial_lead_assessment=True,
                additional_material_candidates=rows,
                eligible_rivals=sorted({r["candidate"] for r in rows
                    if r["state"]=="unknown_current_read_available"}),
                reason="partial_bound_lead_material_competition_assessed",
                lead_local_bml_already_supported=False)
            return report
        report["reason"] = "lead_not_local_bml_with_unknown_x"
        return report
    report["active"] = True
    bound_family = bool(scope and expected)
    # In the graded policy, an absent finite family must not suppress
    # independently anchored material or draft candidates. This is an
    # acquisition opportunity, not a proof of common effect or coverage.
    if not bound_family and not include_material:
        report["reason"] = "no_bound_competitor_family"
        return report
    attempted = set(attempted)
    by_cause = {}
    for rival, details in evaluated:
        cause = rival.identity.split("@", 1)[0]
        if (rival.scope != candidate.scope or cause not in expected or
                details.get("competition_scope_key") != scope):
            continue
        by_cause.setdefault(cause, []).append((rival, details))
    for cause in sorted(expected if bound_family else ()):
        matched = by_cause.get(cause, [])
        if len(matched) != 1:
            report["rivals"].append({"cause": cause, "state": "not_bound" if not matched else "ambiguous_identity",
                                     "candidate_ids": sorted(c.identity for c, _ in matched)})
            continue
        rival, details = matched[0]
        local = {k: rival.conditions[k] for k in "BML"}
        unknown = [k for k, v in local.items() if v == "unknown"]
        row = {"cause": cause, "candidate": rival.identity, "local_conditions": local,
               "unknown_conditions": unknown, "offered": 0, "admitted_distinct_reads": 0,
               "required_together": bool(details.get("all_next_checks_required")),
               "nominal_reads_to_batch": None}
        if details.get("capture_counterwitness"):
            row["capture_counterwitness"] = details["capture_counterwitness"]
        if "conflict" in local.values() or rival.conditions["X"] == "conflict":
            row["state"] = "conflicting_evidence"
        elif "refuted" in local.values():
            row["state"] = "locally_refuted_not_global_exclusion"
        elif not unknown:
            row["state"] = "local_bml_supported"
        elif material_only and not has_material_indication(rival, details):
            # Residual uncertainty stays recorded. Do not count it as a
            # refutation, or generate an obligation merely from the catalogue.
            row["state"] = "unknown_no_material_indication"
            row["potential_stop_effect"] = False
        else:
            checks, together, read_scope = rival_read_set(details, graded=include_material)
            row.update(required_together=together, read_scope=read_scope)
            keys, rejected = set(), 0
            for offer in checks:
                _, admitted = select_check([offer], ledger, registry)
                if not admitted:
                    rejected += 1
                    continue
                wire = admitted[0]
                args = validated_arguments(wire["tool"], wire["arguments"], registry, ledger.namespace)
                if args is None:
                    rejected += 1
                    continue
                key = json.dumps([wire["tool"], args], sort_keys=True)
                if key in attempted:
                    rejected += 1
                    continue
                keys.add(key)
            row.update(offered=len(checks), admitted_distinct_reads=len(keys), rejected_offers=rejected)
            complete = bool(keys) and (not row["required_together"] or not rejected)
            cost = (len(keys) if row["required_together"] else 1) if complete else None
            row["nominal_reads_to_batch"] = cost
            # Quota cross-checking needs at least discovery plus one
            # detail read. The actual remaining names are not guessed.
            if include_material and details.get("quota_capture_context", {}).get("state") == "inventory_unavailable" and cost is not None and read_scope == "capture_context_only":
                cost = max(cost, 2)
            row["minimum_reads_to_witness"] = cost
            decision_relevant = read_scope != "capture_context_only"
            if include_material and not decision_relevant:
                from asrs_relations import historical_creation_pattern
                decision_relevant = bool(historical_creation_pattern(candidate, info, rival, details))
            row["potential_stop_effect"] = decision_relevant if include_material else None
            if not checks:
                row["state"] = ("unknown_capture_counterwitness_only" if row.get("capture_counterwitness")
                                else "unknown_no_validated_offer")
            elif not complete:
                row["state"] = "unknown_no_admitted_batch"
            elif cost > remaining:
                row["state"] = "unknown_budget_blocked"
            elif include_material and not decision_relevant and not include_capture_context:
                row["state"] = "unknown_capture_context_no_stop_effect"
            else:
                row["state"] = "unknown_current_read_available"
                report["eligible_rivals"].append(rival.identity)
        report["rivals"].append(row)
    if include_material:
        report["additional_material_candidates"] = material_rival_reads(
            evaluated, candidate, registry, ledger, attempted, remaining, set(report["eligible_rivals"]),
            lead_info=info, material_only=material_only)
        report["eligible_rivals"].extend(row["candidate"] for row in report["additional_material_candidates"]
                                         if row["state"] == "unknown_current_read_available")
    if include_material:
        # Prefer a currently feasible batch that can test a local
        # condition over capture-only context. Both acquisition policies
        # see the same filtered pool. Unknowns are not removed from the
        # diagnostic state, merely deferred as acquisition goals.
        rows = report["rivals"] + report["additional_material_candidates"]
        decisive = {r["candidate"] for r in rows if r.get("candidate")
                    and r["state"] == "unknown_current_read_available"
                    and (r.get("read_scope") != "capture_context_only" or r.get("potential_stop_effect"))}
        capture = set(report["eligible_rivals"]) - decisive
        report["deferred_capture_rivals"] = sorted(capture) if decisive else []
        if decisive:
            report["eligible_rivals"] = sorted(decisive)
    report["eligible_rivals"] = sorted(set(report["eligible_rivals"]))
    if not bound_family:
        report["reason"] = ("material_rival_read_available_without_bound_family"
                            if report["eligible_rivals"] else "no_bound_competitor_family")
    else:
        report["reason"] = ("known_rival_read_available" if report["eligible_rivals"]
                            else "no_admitted_known_rival_batch")
    return report
