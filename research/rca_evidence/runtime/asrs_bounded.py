"""Bounded discrimination and graded termination, separate from strict X.

The scope is a validator-defined local effect, not the entire incident.
No unknown observation, unavailable read, or missing rival is a refutation.
Only named positive counterwitnesses can establish the bounded predicate.
"""
from asrs_decision import decide
from asrs_relations import (assess_relations, Relation, Obligation, placement_relation,
                            historical_creation_pattern, historical_creation_relation)


def bounded_certificate(candidate, info):
    """Domain semantics first, then common finite proof contract."""
    from asrs_proof import normalize_validated_proof
    certificate = _domain_certificate(candidate, info)
    proof = normalize_validated_proof(candidate, info, certificate)
    # Preserve the existing certificate/report format and all domain guards.
    return certificate if proof and proof.locally_sufficient else None


def _domain_certificate(candidate, info):
    proof = info.get("bounded_discrimination")
    expected = set(info.get("known_rival_causes", ()))
    scope = info.get("competition_scope_key")
    if not proof or not scope or not expected:
        return None
    # Only reviewed domain-specific constructors are accepted. A generic
    # hypothesis list (or a model-supplied confidence) cannot certify K.
    cause = candidate.identity.split("@", 1)[0]
    domains = {
        "service_protocol_mismatch": {
            "service_selector_mismatch": "selector_matches_bound_ready_backend",
            "service_port_mapping_mismatch": "numeric_target_equals_declared_ready_probe_port"},
        "service_selector_mismatch": {
            "service_port_mapping_mismatch": "numeric_target_equals_declared_ready_probe_port",
            "service_protocol_mismatch": "route_protocol_equals_declared_ready_probe_protocol"},
    }
    if proof.get("domain") in {"captured_same_node_stopped_service_predicates",
                                "captured_runtime_operation_provider_state_predicates"}:
        return component_certificate(candidate, info, proof, expected, scope, cause)
    if proof.get("domain") in {"captured_effective_selector_taint_cordon_predicates",
                                "captured_absolute_capacity_and_placement_predicates"}:
        return placement_certificate(candidate, info, proof, expected, scope, cause)
    if proof.get("domain") == "captured_liveness_peer_configuration_predicates":
        return probe_certificate(candidate, info, proof, expected, scope, cause)
    if proof.get("domain") == "captured_quota_rejection_and_account_state":
        return creation_certificate(candidate, info, proof, expected, scope, cause)
    predicates = domains.get(cause)
    if (info.get("validator") != "snapshot_service" or not predicates
            or proof.get("domain") != "bound_service_backend_declared_route_predicates"
            or expected != set(predicates)):
        return None
    witnesses = proof.get("rival_counterwitnesses", {})
    coverage = set(proof.get("coverage_refs", ()))
    if not coverage or not coverage <= candidate.binding.positive or set(witnesses) != expected:
        return None
    for rival, witness in witnesses.items():
        refs = set(witness.get("refs", ()))
        if not refs or not refs <= candidate.binding.positive or witness.get("predicate") != predicates[rival]:
            return None
    if not all(candidate.conditions[k] == "supported" for k in "BML") or candidate.conditions["X"] not in {"unknown", "supported"}:
        return None
    return {"domain": proof["domain"], "scope_key": scope, "K_local": "supported",
            "D_local": "supported", "X_local": "supported", "coverage_refs": sorted(coverage),
            "rival_counterwitnesses": witnesses, "limits": proof["limits"],
            "global_exclusion": candidate.conditions["X"].value}


def creation_certificate(candidate, info, proof, expected, scope, cause):
    from asrs_creation_certificate import DOMAIN, QUOTAS, ALL, ACCOUNT, matching_inventory
    if (cause not in QUOTAS or expected != ALL - {cause}
            or info.get("validator") != "snapshot_quota" or len(scope) != 4
            or scope[0] != "creation" or scope[2:] != [info.get("deployment"),info.get("replicaset")]
            or candidate.identity.split("@",1)[1] != "namespace/"+scope[1]
            or not all(candidate.conditions[k] == "supported" for k in "BML")
            or candidate.conditions["X"] != "unknown"
            or candidate.binding.positive != candidate.mechanism.positive
            or candidate.binding.positive != candidate.linkage.positive
            or info.get("locally_linked_mechanisms") != [cause]):
        return None
    detail = info.get("creation_certificate_context", {})
    quota = info.get("quota_capture_context", {})
    signature = detail.get("signature", {})
    if not signature or not matching_inventory(signature,quota,cause):
        return None
    events = info.get("recorded_rejections", [])
    recent = [e for e in events if not e.get("definitely_older_than_an_observed_rejection")]
    older = [e for e in events if ACCOUNT in e.get("mechanisms", ())]
    if (not recent or any(e.get("mechanisms") != [cause] or signature["dimension"] not in e.get("quota_dimensions", ())
                          for e in recent)
            or any(not set(e.get("mechanisms", ())) <= {cause,ACCOUNT} or not e.get("mechanisms")
                   for e in events)
            or not {e.get("source") for e in events} <= candidate.linkage.positive
            or bool(older) != detail.get("older_account_events")
            or any(not e.get("definitely_older_than_an_observed_rejection") for e in older)):
        return None
    for old in older:
        for new in recent:
            a,b = old.get("last_displayed_age_seconds"),new.get("last_displayed_age_seconds")
            if not a or not b or a[0] <= b[1]:
                return None
    quota_refs = set(detail.get("quota_refs", ()))
    account_refs = set(detail.get("account_refs", ()))
    binding = candidate.binding.positive
    if (not info.get("configured_account") or not binding < quota_refs
            or quota_refs != set(quota.get("refs", ())) or not account_refs
            or account_refs & quota_refs
            or not account_refs <= set(info.get("current_context",{}).get("configured_account_present_refs", ()))
            or set(proof.get("coverage_refs", ())) != quota_refs | account_refs):
        return None
    witnesses = {r:{"predicate":"dimension_not_in_cross_checked_displayed_quota_inventory",
                    "refs":sorted(quota_refs)} for r in sorted(QUOTAS - {cause})}
    witnesses[ACCOUNT] = {"predicate":"configured_account_exact_identity_present_at_capture",
                          "refs":sorted(binding | account_refs)}
    if proof.get("rival_counterwitnesses") != witnesses:
        return None
    return {"domain":DOMAIN,"scope_key":scope,"K_local":"supported","D_local":"supported",
            "X_local":"supported","coverage_refs":sorted(quota_refs | account_refs),
            "rival_counterwitnesses":witnesses,"limits":proof["limits"],
            "historical_account_events":bool(older),"account_observation_refs":sorted(account_refs),
            "global_exclusion":candidate.conditions["X"].value}


def certified_historical(certificate, historical):
    if not historical:
        return True
    from asrs_creation_certificate import DOMAIN, ACCOUNT
    if not certificate or certificate.get("domain") != DOMAIN or not certificate.get("historical_account_events"):
        return False
    scope = certificate["scope_key"]
    return (len(historical) == 1
            and historical[0].get("candidate") == ACCOUNT+"@app/"+scope[2]
            and historical[0].get("relation") == "older_observed_rejection_current_account_present"
            and bool(set(historical[0].get("refs", ())) & set(certificate["account_observation_refs"])))


def probe_certificate(candidate, info, proof, expected, scope, cause):
    from asrs_runtime_faults import CAUSES, LIVE_PROTOCOL, LIVE_PORT
    if (cause not in {LIVE_PROTOCOL, LIVE_PORT} or expected != CAUSES - {cause}
            or info.get("validator") != "snapshot_runtime" or len(scope) != 5
            or scope[0] != "captured_probe_effect"
            or scope[2:] != [candidate.identity.split("@", 1)[1], info.get("pod"), info.get("replicaset")]
            or not all(candidate.conditions[k] == "supported" for k in "BML")
            or candidate.conditions["X"] not in {"unknown", "supported"}):
        return None
    context = info.get("probe_context", {})
    detail = info.get("probe_discrimination", {})
    port = context.get("declared_port")
    live, ready = context.get("liveness"), context.get("readiness")
    refs = candidate.binding.positive | candidate.linkage.positive
    if (detail.get("domain") != proof["domain"] or detail.get("lead") != cause
            or detail.get("peer_ready") is not True or not port or ready != ["grpc", port]
            or set(context.get("mechanisms", ())) != {cause}
            or not context.get("liveness_killing_observed") or not context.get("restart_count")
            or not candidate.binding.positive or not candidate.binding.positive <= candidate.linkage.positive
            or candidate.mechanism.positive != candidate.binding.positive
            or set(detail.get("refs", ())) != refs or set(proof.get("coverage_refs", ())) != refs):
        return None
    if cause == LIVE_PROTOCOL:
        if live != ["http", port] or set(context.get("linked", ())) != {cause} or refs != candidate.binding.positive:
            return None
        rival, predicate = LIVE_PORT, "liveness_numeric_target_matches_ready_peer"
    else:
        corroboration = info.get("port_effect_corroboration", {})
        if (not isinstance(live, list) or len(live) != 2 or live[0] != "grpc" or live[1] == port
                or not refs - candidate.binding.positive
                or set(corroboration.get("refs", ())) != refs or corroboration.get("cause") != cause
                or corroboration.get("failed_port") != live[1]
                or corroboration.get("working_candidate_port") != port):
            return None
        rival, predicate = LIVE_PROTOCOL, "liveness_protocol_matches_ready_peer"
    witnesses = proof.get("rival_counterwitnesses", {})
    if (detail.get("rival") != rival or detail.get("predicate") != predicate
            or witnesses != {rival: {"predicate": predicate, "refs": sorted(candidate.binding.positive)}}
            or set(proof.get("outside_domain_causes", ())) != expected - {rival}):
        return None
    return {"domain": proof["domain"], "scope_key": scope, "K_local": "supported",
            "D_local": "supported", "X_local": "supported", "coverage_refs": sorted(refs),
            "rival_counterwitnesses": witnesses, "outside_domain_causes": sorted(expected - {rival}),
            "limits": proof["limits"], "global_exclusion": candidate.conditions["X"].value}


def component_certificate(candidate, info, proof, expected, scope, cause):
    from asrs_component_effect import COMPONENT_CAUSES, NODE_COMPONENTS
    if (cause not in COMPONENT_CAUSES or info.get("validator") != "snapshot_component"
            or expected != NODE_COMPONENTS - {cause} or scope != ["node_component_context", candidate.identity.split("@", 1)[1]]
            or not all(candidate.conditions[k] == "supported" for k in "BML")
            or candidate.conditions["X"] not in {"unknown", "supported"}):
        return None
    detail = info.get("component_discrimination", {})
    effect = info.get("component_effect", {})
    if (detail.get("scope") != "captured_same_node_stopped_service_predicates"
            or detail.get("adverse") != []
            or effect.get("node") != scope[1].removeprefix("node/")
            or effect.get("component") != COMPONENT_CAUSES[cause] or not effect.get("pod_witnesses")):
        return None
    anchors = candidate.binding.positive | candidate.mechanism.positive | candidate.linkage.positive
    if set(detail.get("anchor_refs", ())) != anchors or set(effect.get("refs", ())) != candidate.linkage.positive:
        return None
    peer, = set(COMPONENT_CAUSES) - {cause}
    if detail.get("operation_peer") != peer:
        return None
    if proof["domain"] == "captured_same_node_stopped_service_predicates":
        if detail.get("missing") != [] or detail.get("blocked") != []:
            return None
        required = expected
    else:
        required = {peer}
    witnesses = proof.get("rival_counterwitnesses", {})
    running = detail.get("running_witnesses", {})
    if (set(witnesses) != required or any(running.get(k) != w for k, w in witnesses.items())
            or set(proof.get("outside_domain_causes", ())) != expected - required):
        return None
    used = set(anchors)
    for witness in witnesses.values():
        refs = set(witness.get("refs", ()))
        if not refs or refs & used or witness.get("predicate") != "same_node_component_service_active_running":
            return None
        used.update(refs)
    if set(proof.get("coverage_refs", ())) != used:
        return None
    return {"domain": proof["domain"], "scope_key": scope, "K_local": "supported",
            "D_local": "supported", "X_local": "supported", "coverage_refs": sorted(used),
            "rival_counterwitnesses": witnesses, "outside_domain_causes": sorted(expected - required),
            "limits": proof["limits"], "global_exclusion": candidate.conditions["X"].value}


def placement_certificate(candidate, info, proof, expected, scope, cause):
    from asrs_predicates import exceeds_all_bounds
    from asrs_scheduling import CAUSES, CORDON, SELECTOR, TAINT, CPU, MEMORY
    predicates = {CORDON, SELECTOR, TAINT}
    capacity_domain = proof["domain"] == "captured_absolute_capacity_and_placement_predicates"
    if capacity_domain:
        if cause not in {CPU, MEMORY}:
            return None
        predicates.add(cause)
    if (cause not in predicates or expected != CAUSES - {cause}
            or info.get("validator") != "snapshot_scheduling"
            or len(scope) != 5 or scope[0] != "captured_pending_pod_placement"
            or scope[2:] != [candidate.identity.split("@", 1)[1], info.get("pod"), info.get("replicaset")]
            or not all(candidate.conditions[k] == "supported" for k in "BML")
            or candidate.conditions["X"] not in {"unknown", "supported"}
            or set(info.get("locally_linked_mechanisms", ())) != {cause}
            or info.get("unclassified_restrictions") != []):
        return None
    observed = info.get("captured_placement_predicates", {})
    placement = info.get("placement_domain", {})
    nodes = set(observed.get("nodes", ()))
    refs = set(observed.get("refs", ()))
    blocks = {k: set(v) for k, v in observed.get("blocked", {}).items()}
    if capacity_domain:
        detail = info.get("capacity_discrimination", {})
        resource = "cpu" if cause == CPU else "memory"
        capacities = detail.get("allocatable", {})
        if (detail.get("resource") != resource or set(capacities) != nodes
                or set(detail.get("refs", ())) != refs
                or detail.get("request_lower_bound") != info.get(resource + "_request_lower_bound")
                or not nodes - blocks.get(CORDON, set())
                or blocks.get(SELECTOR) != set() or blocks.get(TAINT) != set()
                or cause in blocks):
            return None
        if not exceeds_all_bounds(detail.get("request_lower_bound"), capacities.values()):
            return None
        blocks[cause] = set(nodes)
    if (observed.get("scope") != "captured_effective_selector_taint_cordon_predicates" or not nodes
            or nodes != set(placement.get("nodes", ())) or nodes != set(proof.get("nodes", ()))
            or not refs or refs != set(placement.get("refs", ())) or refs != set(proof.get("coverage_refs", ()))
            or not candidate.binding.positive <= refs
            or not refs <= candidate.mechanism.positive or not refs <= candidate.linkage.positive
            or set(blocks) != predicates or any(not v <= nodes for v in blocks.values())
            or blocks[CORDON] != set(placement.get("cordoned_nodes", ()))
            or blocks[cause] != nodes or set(proof.get("lead_blocked_nodes", ())) != nodes
            or set(proof.get("predicate_causes", ())) != predicates
            or set(proof.get("outside_domain_causes", ())) != CAUSES - predicates):
        return None
    witnesses = proof.get("rival_counterwitnesses", {})
    if set(witnesses) != predicates - {cause}:
        return None
    for rival, witness in witnesses.items():
        clear = nodes - blocks[rival]
        if (not clear or (rival != CORDON and clear != nodes)
                or set(witness.get("clear_nodes", ())) != clear
                or set(witness.get("refs", ())) != refs
                or witness.get("predicate") != "explicit_captured_predicate_not_independently_sufficient"):
            return None
    return {"domain": proof["domain"], "scope_key": scope, "K_local": "supported",
            "D_local": "supported", "X_local": "supported", "coverage_refs": sorted(refs),
            "predicate_causes": sorted(predicates), "outside_domain_causes": sorted(CAUSES - predicates),
            "nodes": sorted(nodes), "lead_blocked_nodes": sorted(nodes),
            "rival_counterwitnesses": witnesses, "limits": proof["limits"],
            "global_exclusion": candidate.conditions["X"].value}


def certified_contributors(certificate, contributors):
    """A partial cordon is not independently sufficient when the lead is
    proven to block ALL nodes, including those currently cordoned."""
    if not contributors:
        return True
    if not certificate or certificate.get("domain") not in {"captured_effective_selector_taint_cordon_predicates",
            "captured_absolute_capacity_and_placement_predicates"}:
        return False
    from asrs_scheduling import CORDON
    witness = certificate["rival_counterwitnesses"].get(CORDON, {})
    nodes = set(certificate["nodes"])
    clear = set(witness.get("clear_nodes", ()))
    scope = certificate["scope_key"]
    return (len(contributors) == 1 and bool(clear) and clear < nodes
            and contributors[0]["candidate"] == CORDON + "@" + scope[2]
            and contributors[0]["relation"] == "complementary_partial_placement_constraint"
            and set(contributors[0]["blocked_nodes"]) == nodes - clear
            and set(contributors[0]["unblocked_by_this_constraint"]) == clear
            and set(contributors[0]["refs"]) == set(witness.get("refs", ())))


def rival_matrix(evaluated, lead, info, certificate, contributors, historical, material, unresolved, conflicts, absent, competition):
    """Inspectible per-rival adjudication; source refs remain attached.

    Unknown open-set hypotheses and unbound expected identities remain
    explicit even when one local predicate is successfully discriminated.
    """
    rows = []
    scope = info.get("competition_scope_key")
    expected = set(info.get("known_rival_causes", ()))
    relations = {r["candidate"]: r for r in contributors}
    past = {r["candidate"]: r for r in historical}
    checks = {r["candidate"]: r for r in (competition or {}).get("rivals", ())
              if r.get("candidate")}
    checks.update({r["candidate"]: r for r in (competition or {}).get("additional_material_candidates", ())})
    for rival, detail in evaluated:
        if rival.scope != lead.scope or rival.identity == lead.identity:
            continue
        cause = rival.identity.split("@", 1)[0]
        same = bool(scope and detail.get("competition_scope_key") == scope)
        if not ((same and cause in expected) or detail.get("candidate_source") == "draft"
                or rival.identity in material or rival.identity in conflicts or rival.identity in relations
                or rival.identity in unresolved or rival.identity in past):
            continue
        conditions = {}
        for key, finding in zip("BML", (rival.binding, rival.mechanism, rival.linkage)):
            conditions[key] = {"verdict": finding.verdict.value, "positive": sorted(finding.positive),
                               "negative": sorted(finding.negative), "conflicts": sorted(finding.source_conflicts)}
        row = {"candidate": rival.identity, "cause": cause, "same_effect_scope": same,
               "source": detail.get("candidate_source", "validator"), "conditions": conditions,
               "state": "unknown", "coverage": "not_global_exclusion"}
        if rival.identity in conflicts:
            row["state"] = "conflict"
        elif any(c["verdict"] == "refuted" for c in conditions.values()):
            row["state"] = "local_refutation"
        elif rival.identity in relations:
            row.update(state="contributing_constraint", relation=relations[rival.identity])
        elif rival.identity in past:
            row.update(state="historical_competitor_retained", relation=past[rival.identity])
        elif rival.identity in material:
            row["state"] = "material_competitor"
        elif same and certificate and cause in certificate["rival_counterwitnesses"]:
            row.update(state="bounded_predicate_discriminated",
                       witness=certificate["rival_counterwitnesses"][cause])
        elif detail.get("capture_counterwitness"):
            row.update(state="capture_counterwitness_only", witness=detail["capture_counterwitness"])
        if checks.get(rival.identity):
            row["acquisition_state"] = checks[rival.identity]["state"]
        rows.append(row)
    rows.extend({"cause": cause, "candidate": None, "state": "unbound_or_ambiguous_identity",
                 "coverage": "unverified"} for cause in sorted(set(absent)))
    rows.append({"candidate": None, "cause": "other", "state": "open_set_unknown",
                 "coverage": "unverified"})
    return rows


def observable_obligations(evaluated, candidate, info, assessments, report):
    """Identify positive competing indications, not an exhaustive universe.

    Unknown without a validated mechanism/effect is residual uncertainty.
    A domain validator may also report a material indication that is not
    itself sufficient to promote a four-valued finding.
    """
    assessed = {r.candidate: r for r in assessments}
    blockers = []
    for rival, detail in evaluated:
        if rival.scope != candidate.scope or rival.identity == candidate.identity:
            continue
        relation = assessed[rival.identity]
        if relation.obligation == Obligation.LOCAL_REFUTATION:
            continue
        if (relation.obligation in {Obligation.BLOCKING, Obligation.CERTIFICATE_REQUIRED}
                or any(rival.conditions[k] == "supported" for k in "ML")
                or detail.get("material_observation")):
            blockers.append(rival.identity)
        elif not report and (detail.get("next_checks") or detail.get("graded_binding_next_checks")
                             or detail.get("advisor_read_alternatives")):
            # Fixed-prefix comparison has no actual admitted-action report.
            # An unresolved read offer is not proof of unreachability.
            blockers.append(rival.identity)
    pending = sorted({r["candidate"] for r in
                      list(report.get("rivals", ())) + list(report.get("additional_material_candidates", ()))
                      if r.get("candidate") and r.get("state") in
                      {"unknown_current_read_available", "unknown_budget_blocked"}
                      and r.get("potential_stop_effect") is not False})
    return sorted(set(blockers)), pending


def graded_decide(evaluated, *, proposed, format_valid, remaining_tools, remaining_models,
                  next_action=None, next_action_model_cost=0, competition=None, observable=False):
    """Keep global X unchanged; separate local confirmation and provisional output.

    A provisional result is NOT an accepted native submission. The original
    scorer receives abstention; the draft is retained in an explicitly
    qualified report. A bounded confirmation accepts only the scoped
    diagnosis, never claims global X. Old strict and BML arms are unchanged.
    """
    candidates = [c for c, _ in evaluated]
    base = decide(candidates, scope="snapshot", proposed=proposed, format_valid=format_valid,
                  remaining_tools=remaining_tools, remaining_models=remaining_models,
                  next_action=next_action, next_action_model_cost=next_action_model_cost)
    result = dict(base, acceptance_policy="observable_sufficient" if observable else "graded_bounded", terminal_status="unresolved",
                  bounded_certificate=None, unresolved_rivals=[], material_rivals=[],
                  candidate_scope="local_effect_not_complete_incident")
    lead = next(((c, info) for c, info in evaluated if c.identity == proposed and c.scope == "snapshot"), None)
    if not lead:
        return dict(result, terminal_status="need_more_evidence" if base["decision"] == "continue" else "stalled")
    candidate, info = lead
    scope = info.get("competition_scope_key")
    expected = set(info.get("known_rival_causes", ()))
    # Include observed and draft candidates, including cross-family causes.
    # No topology rule is available to prove a different object's irrelevance.
    # Conservatively preserve other positive B/M candidates as material.
    conflicts = [c.identity for c in candidates if c.scope == "snapshot" and "conflict" in c.conditions.values()]
    assessments = assess_relations(evaluated,candidate,info)
    # Preserve the historical distinction between a conflicting candidate
    # and an otherwise material one; both block acceptance.
    material = [r.candidate for r in assessments if r.obligation==Obligation.BLOCKING
                and r.reason!="conflicting_evidence"]
    unresolved = [r.candidate for r in assessments if r.obligation==Obligation.UNRESOLVED]
    contributors = [r.witness for r in assessments if r.relation==Relation.CONTRIBUTING]
    historical = [r.witness for r in assessments if r.relation==Relation.HISTORICAL]
    report = competition or {}
    absent = [r["cause"] for r in report.get("rivals", ())
              if r.get("state") in {"not_bound", "ambiguous_identity"}]
    # An absent report (e.g. offline fixed-prefix replay) is not evidence
    # that all expected rival identities were present.
    for cause in expected:
        matches = [c for c, details in evaluated if c.scope == candidate.scope
                   and c.identity != proposed and c.identity.split("@", 1)[0] == cause
                   and scope and details.get("competition_scope_key") == scope]
        if len(matches) != 1:
            absent.append(cause)
    certificate = bounded_certificate(candidate, info)
    result.update(bounded_certificate=certificate, unresolved_rivals=sorted(set(unresolved)),
                  material_rivals=sorted(set(material)), conflicting_candidates=sorted(set(conflicts)),
                  contributing_constraints=contributors, historical_competitors=historical,
                  unbound_known_rivals=sorted(set(absent)), coverage_limits=info.get("coverage_limits", []))
    result["rival_matrix"] = rival_matrix(evaluated, candidate, info, certificate, contributors, historical,
                                        material, unresolved, conflicts, absent, competition)
    assessed = {r.candidate:r for r in assessments}
    for row in result["rival_matrix"]:
        assessment = assessed.get(row.get("candidate"))
        if assessment:
            row.update(relation_state=assessment.relation.value,
                       stop_obligation=assessment.obligation.value,
                       relation_reason=assessment.reason)
        else:
            row.update(relation_state="unknown",stop_obligation="unresolved",
                       relation_reason="unbound_or_open_set")
    if info.get("displayed_failure_class"):
        result["displayed_failure_class"] = info["displayed_failure_class"]
    unique = base["local_bml_candidates"] == [proposed]
    good = (format_valid and unique and not conflicts and not material
            and candidate.conditions["X"] in {"unknown", "supported"})
    if good and base["decision"] == "accept":
        return dict(result, terminal_status="resolved_strict", qualification="strict_global_exclusion")
    # Do not use a local certificate to discharge a different scope or an
    # unresolved draft hypothesis. Known rivals within this exact scope
    # are compared by the certificate; others remain uncertainty.
    if (good and certificate and certified_contributors(certificate, contributors)
            and certified_historical(certificate, historical)):
        # The certificate covers only the explicit local predicates.
        # A distinct bound rival with a pending discriminative read still
        # deserves investigation before a local acceptance.
        # A certificate discharges only its named predicate within its own
        # scope, not another target carrying the same cause label.
        admissible = set(report.get("eligible_rivals", ()))
        distinct = [r for r in list(report.get("rivals", ())) + list(report.get("additional_material_candidates", ()))
                    if r.get("candidate") in admissible
                    and r.get("state") == "unknown_current_read_available"
                    and (r.get("cause") not in certificate["rival_counterwitnesses"]
                         or r.get("scope_key", report.get("scope_key")) != scope)]
        if base["decision"] == "continue" and distinct:
            return dict(result, terminal_status="need_more_evidence")
        return dict(result, decision="accept", eligible=[proposed], next_action=None,
                    reason="bounded_local_discrimination", terminal_status="resolved_bounded_local",
                    qualification="bounded_local_configuration_not_global_exclusion")
    if base["decision"] == "continue":
        return dict(result, terminal_status="need_more_evidence")
    if observable:
        blockers, pending = observable_obligations(evaluated, candidate, info, assessments, report)
        # A scope-bound BML is still necessary. Do not promote missing
        # evidence, manufacture X, or let a spent budget qualify a rival.
        qualified = bool(good and isinstance(scope, (list, tuple)) and scope
                         and all(isinstance(x, str) and x for x in scope)
                         and info.get("validator") not in {None, "uncovered", "snapshot_performance_context"}
                         and all(f.positive and all(type(ref) is int and ref != 0 for ref in f.positive)
                                 for f in (candidate.binding, candidate.mechanism, candidate.linkage))
                         and not blockers and not pending and next_action is None
                         and base.get("blocked_by") != "budget")
        result["observable_competition"] = {
            "scope": "observed_material_competition_not_global_exclusion",
            "qualified": qualified, "positive_or_unassessed_read_rivals": blockers,
            "pending_discriminative_reads": pending,
            "unbound_known_rivals": sorted(set(absent)),
            "open_set_retained": True}
        if qualified:
            return dict(result, decision="accept", eligible=[proposed], next_action=None,
                        reason="observable_local_sufficiency",
                        terminal_status="resolved_observable_local",
                        qualification="observable_local_attribution_not_global_exclusion")
    if good and scope and expected:
        return dict(result, decision="abstain", reason="local_attribution_residual_uncertainty",
                    terminal_status="provisionally_resolved",
                    qualification="provisional_local_attribution_not_accepted",
                    provisional_candidate=proposed)
    return dict(result, decision="abstain", next_action=None, terminal_status="stalled",
                reason="material_rival_or_conflict" if material or conflicts else base["reason"])


def qualified_alternative(evaluated, proposed, *, observable=False):
    """Recommend a unique independently qualified alternative for re-drafting.

    Never rerank or submit on behalf of the model. A candidate that is only
    provisional or a candidate with material/conflicting rivals is ineligible.
    A repaired draft must undergo the ordinary gate and fresh review.
    """
    local = [c for c, _ in evaluated if c.scope == "snapshot"
             and all(c.conditions[k] == "supported" for k in "BML")]
    if len(local) != 1 or local[0].identity == proposed:
        return None
    candidate = local[0]
    gate = graded_decide(evaluated, proposed=candidate.identity, format_valid=True,
                         remaining_tools=0, remaining_models=0, observable=observable)
    if gate["decision"] != "accept":
        return None
    cause, target = candidate.identity.split("@", 1)
    return {"root_cause": cause, "fault_object": target,
            "qualification": gate["qualification"],
            "observation_refs": {k: sorted(f.positive) for k, f in
                                 zip("BML", (candidate.binding, candidate.mechanism, candidate.linkage))}}
