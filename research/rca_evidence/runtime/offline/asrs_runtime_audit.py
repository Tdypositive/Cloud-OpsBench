"""Read-only, label-free export of ASRS runtime decision telemetry.

Export only fixed vocabulary, counts, booleans, and planned public case IDs.
Never export candidate identities, tool arguments, prompts, raw observations,
model replies, exception messages, or evidence contents. Missing telemetry is
not evidence of absence. This module does not participate in diagnosis.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re

VERDICTS = frozenset(("unknown", "supported", "refuted", "conflict"))
STATUSES = frozenset(("accept", "abstain", "max_steps", "format_incomplete", "run_failure", "continue"))
TERMINALS = frozenset(("execution_limit", "unresolved", "need_more_evidence", "stalled", "provisionally_resolved", "resolved_strict", "resolved_bounded_local", "resolved_observable_local", "resolved_observable_semantic"))
REASONS = frozenset(("execution_limit", "unique_qualified_proposal", "unique_local_bml_proposal", "multiple_local_bml_candidates",
    "multiple_qualified_candidates", "proposal_not_qualified_candidate", "invalid_submission_format",
    "evidence_conflict", "no_candidate_in_scope", "incomplete_or_refuted_conditions",
    "local_attribution_residual_uncertainty", "material_rival_or_conflict", "bounded_local_discrimination",
    "fresh_review_required", "review_guard", "provisional_review_guard", "automatic_read_not_executed",
    "review_budget_exhausted", "numbered_review_unvalidated", "review_evidence_changed",
    "qualified_alternative_requires_fresh_draft", "observable_local_sufficiency", "unreviewed_provisional_not_native_accept", "observable_semantic_assisted"))
RIVAL_STATES = frozenset(("not_bound", "ambiguous_identity", "conflicting_evidence",
    "locally_refuted_not_global_exclusion", "local_bml_supported", "unknown_capture_counterwitness_only",
    "unknown_no_validated_offer", "unknown_no_admitted_batch", "unknown_budget_blocked",
    "unknown_capture_context_no_stop_effect", "unknown_current_read_available"))
READ_STATES = frozenset(("read", "no_new_read", "budget"))
ARMS = frozenset(("historical", "strict", "bml_ablation", "bml_direct_fill",
    "direct_autonomous", "cdea_autonomous", "direct_strict", "cdea_strict", "direct_graded", "cdea_graded",
    "legacy_cdea_autonomous", "legacy_cdea_graded", "direct_observable", "cdea_observable", "direct_semantic_shadow", "cdea_semantic_shadow", "direct_semantic_assisted", "cdea_semantic_assisted"))


def token(value, allowed):
    return value if isinstance(value, str) and value in allowed else "missing" if value is None else "other"


def number(value):
    return value if type(value) is int and value >= 0 else None


def mapping(value):
    return value if isinstance(value, dict) else {}


def sequence(value):
    return value if isinstance(value, list) else []


def flag(value):
    return value if type(value) is bool else None


def gate_summary(gate):
    if not gate:
        return None
    proposed = gate.get("proposed")
    conditions = mapping(gate.get("conditions"))
    lead = mapping(conditions.get(proposed)) if isinstance(proposed, str) else {}
    from asrs_relations import Relation, Obligation
    rows = [mapping(row) for row in sequence(gate.get("rival_matrix"))]
    relation_counts = Counter(token(row.get("relation_state"), {v.value for v in Relation}) for row in rows)
    obligation_counts = Counter(token(row.get("stop_obligation"), {v.value for v in Obligation}) for row in rows)
    return {"decision": token(gate.get("decision"), STATUSES),
            "relation_counts":dict(relation_counts),
            "stop_obligation_counts":dict(obligation_counts),
            "reason": token(gate.get("reason"), REASONS),
            "terminal": token(gate.get("terminal_status"), TERMINALS),
            "blocked_by": token(gate.get("blocked_by"), {"budget", "no_validated_action"}),
            "lead_conditions": {k: token(lead.get(k), VERDICTS) for k in "BMLX"},
            "local_bml_count": len(sequence(gate.get("local_bml_candidates"))),
            "eligible_count": len(sequence(gate.get("eligible"))),
            "bounded_certificate_present": bool(gate.get("bounded_certificate")),
            "certificate_domain": token(mapping(gate.get("bounded_certificate")).get("domain"),
                {"bound_service_backend_declared_route_predicates", "captured_same_node_stopped_service_predicates",
                 "captured_runtime_operation_provider_state_predicates",
                 "captured_effective_selector_taint_cordon_predicates",
                 "captured_liveness_peer_configuration_predicates",
                 "captured_absolute_capacity_and_placement_predicates",
                 "captured_quota_rejection_and_account_state"}),
            "certificate_outside_domain_count": len(sequence(mapping(gate.get("bounded_certificate")).get("outside_domain_causes"))),
            **{k + "_count": len(sequence(gate.get(k))) for k in
               ("material_rivals", "unresolved_rivals", "conflicting_candidates",
                "historical_competitors", "contributing_constraints", "unbound_known_rivals", "coverage_limits")}}


def plan_summary(plan):
    competition = mapping(plan.get("competition_gaps"))
    groups = [mapping(g) for g in sequence(plan.get("candidate_read_sets"))]
    rivals = sequence(competition.get("rivals")) + sequence(competition.get("additional_material_candidates"))
    return {"selected": bool(plan.get("selected")),
            "planning_mode": token(plan.get("planning_mode"), {"alternative_recovery","lead_or_competition"}),
            "alternative_reachable_batches": number(plan.get("alternative_reachable_batches")),
            "lead_batch_admitted": flag(plan.get("lead_batch_admitted")),
            "lead_local_bml_already_supported": flag(plan.get("lead_local_bml_already_supported")),
            "offered_batches": len(groups),
            "admitted_batches": sum(number(g.get("nominal_reads_to_current_batch")) is not None for g in groups),
            "rejected_offers": sum(number(g.get("rejected_offers")) or 0 for g in groups),
            "competition_active": flag(competition.get("active")),
            "coverage_read_available": flag(competition.get("coverage_read_available")),
            "rival_states": dict(Counter(token(mapping(r).get("state"), RIVAL_STATES) for r in rivals))}


def lead_source_summary(event):
    """Fixed validator-family and source-gap telemetry, never identities."""
    gate = mapping(event.get("asrs_decision"))
    proposed = gate.get("proposed")
    rows = [mapping(row) for row in sequence(event.get("asrs_conditions"))]
    lead = [row for row in rows if isinstance(proposed,str) and row.get("candidate")==proposed]
    if len(lead) != 1:
        return None
    detail = lead[0]
    validator = token(detail.get("validator"), {
        "snapshot_service","snapshot_component","snapshot_scheduling","snapshot_runtime",
        "snapshot_quota","snapshot_account","snapshot_startup","snapshot_performance_context","uncovered"})
    limits = {"registry_attempt_history_not_complete","missing_secret_not_proven_by_auth_failure",
              "per_pod_cpu_series_unavailable","controlled_network_path_measurements_unverified",
              "request_window_and_path_binding_unverified","listener_inventory_unverified",
              "probe_timing_counterfactual_unverified","oom_cgroup_attribution_unverified",
              "no_validated_complete_competitor_universe","no_attempt_bound_quota_and_account_inventory",
              "complete_component_and_network_exclusion_unverified","request_path_unverified"}
    link_limits = {"secret_absence_not_independently_verified","unclassified_or_ambiguous_pull_error",
                   "single_waiting_image_not_bound","pod_not_pending","effective_pod_affinity_not_independently_observed",
                   "joint_or_ambiguous_placement_blockers","unclassified_recent_rejection",
                   "current_link_not_established","alternative_target_listener_not_independently_excluded"}
    return {"validator_family":validator,"link_limit":token(detail.get("link_limit"),link_limits),
            "known_coverage_limits":sorted({v for v in sequence(detail.get("coverage_limits"))
                                           if isinstance(v,str) and v in limits}),
            "scope_bound":bool(detail.get("competition_scope_key")),
            "local_read_offers":len(sequence(detail.get("next_checks"))),
            "binding_discovery_offers":len(sequence(detail.get("graded_binding_next_checks"))),
            "secret_warning_present":flag(detail.get("secret_retrieval_warning")),
            "secret_template_match":flag(mapping(detail.get("secret_context")).get("template_warning_match")),
            "secret_inventory_status":token(mapping(detail.get("secret_context")).get("inventory_status"),
                {"matching_name_observed","observed_without_verified_presence","attempted_no_observed_return","not_requested"}),
            "secret_inventory_attempt_count":number(mapping(detail.get("secret_context")).get("inventory_attempt_count")),
            "performance_source_reason":token(mapping(detail.get("performance_context")).get("source_reason"),
                {"parsed_aggregate","unsupported_or_malformed_return","conflicting_observations","attempted_no_observed_return","not_requested"}),
            "performance_source_status":token(mapping(detail.get("performance_context")).get("status"),
                                               {"observed_aggregate","unverified"})}


def candidate_state_summary(event):
    """No identities or observation references leave the runner."""
    from asrs_state import Acquisition
    state = mapping(event.get("candidate_state"))
    if not state:
        return None
    rows = [mapping(row) for row in sequence(state.get("candidates"))]
    allowed = {v.value for v in Acquisition}
    proposed = mapping(event.get("asrs_decision")).get("proposed")
    lead = [r for r in rows if isinstance(proposed,str) and r.get("candidate")==proposed]
    return {"candidate_count":len(rows),
            "acquisition_counts":dict(Counter(token(r.get("acquisition"),allowed) for r in rows)),
            "lead_acquisition":token(lead[0].get("acquisition"),allowed) if len(lead)==1 else "missing",
            "remaining_tools":number(mapping(state.get("remaining")).get("tools")),
            "remaining_models":number(mapping(state.get("remaining")).get("models"))}


def summarize_events(events):
    rounds = []
    attempted = set()
    repeats = 0
    for event in sequence(events):
        event = mapping(event)
        if event.get("asrs_policy") not in {"graded_bounded", "strict_snapshot", "bml_ablation", "observable_sufficient"}:
            continue
        follows = []
        for read in sequence(event.get("strict_followups")):
            read = mapping(read)
            action = mapping(read.get("action"))
            # Signatures stay in local memory; only the repeat count is exported.
            if action:
                signature = json.dumps(action, sort_keys=True)
                repeats += signature in attempted
                attempted.add(signature)
            follows.append({"status": token(read.get("status"), READ_STATES),
                            "before": gate_summary(mapping(read.get("decision_before")))})
        plans = sequence(event.get("runtime_plans"))
        partial = not plans and bool(event.get("runtime_plan"))
        if partial:
            plans = [event["runtime_plan"]]
        lead = mapping(event.get("lead_candidate"))
        reviewed = mapping(event.get("reviewed_candidate"))
        limit = mapping(event.get("execution_limit"))
        rounds.append({"round": number(event.get("round")),
                       "execution_limit": {
                           "resource": token(limit.get("resource"), {"models","tools"}),
                           "planned_action": token(limit.get("planned_action"),
                               {"read","redraft","repair","review","semantic_review","semantic_read",
                                "incident_review","joint_review","competitive_review","continue"}),
                           "planned_gate": gate_summary(mapping(event.get("planned_asrs_decision"))),
                       } if limit else None,
                       "review_phase": token(event.get("review_phase"), {"qualified_stable_evidence",
                           "skipped_independent_gate_stalled", "skipped_provisional_not_native_accept", "deferred_new_observations", "deferred_qualified_alternative"}),
                       "review_attempts": len(sequence(event.get("review_attempts"))),
                       "review_verdict": token(event.get("verdict"), {"supported", "refuted", "unknown", "conflict", "insufficient"}),
                       "review_matches_lead": lead == reviewed if lead and reviewed else None,
                       "validator_error": bool(event.get("asrs_error")),
                       "provisional_prediction_present": bool(event.get("provisional_prediction")),
                       "unreviewed_provisional_prediction_present": bool(event.get("unreviewed_provisional_prediction")),
                       "event_decision": token(event.get("decision"), STATUSES),
                       "stop_transitions": [{"action":token(mapping(t).get("action"),
                            {"read","repair","redraft","review","accept","abstain","provisional","joint_review","incident_review","continue"}),
                            "reason":token(mapping(t).get("reason"), REASONS | {
                                "admitted_evidence_action","read_budget_or_action_unavailable","read_action_unavailable",
                                "independent_gate_stalled","qualified_stable_evidence"}),
                            "minimum_tools":number(mapping(t).get("minimum_tools")),
                            "minimum_models":number(mapping(t).get("minimum_models"))}
                            for t in sequence(event.get("stop_transitions"))],
                       "gate": gate_summary(mapping(event.get("asrs_decision"))),
                       "lead_source": lead_source_summary(event),
                       "candidate_state_summary": candidate_state_summary(event),
                       "plans": [plan_summary(mapping(p)) for p in plans],
                       "plans_partial": partial, "automatic_reads": follows})
    return {"review_round_count": len(rounds),
            "repeated_automatic_action_attempts": repeats,
            "last_review": rounds[-1] if rounds else None,
            "rounds": rounds}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(output):
    output = Path(output)
    plan = read(output / "plan.json")
    from pre_submit_audit import from_run
    rows = []
    for item in plan["assignments"]:
        case = item["case"]
        if not re.fullmatch(r"boutique/[a-z_]+/[0-9]+", case):
            raise ValueError("Invalid planned case identity")
        for arm in item["arms"]:
            if arm not in ARMS:
                raise ValueError("Invalid planned arm")
            path = output / case / arm
            result_path, review_path = path / "result.json", path / "reviews.json"
            result = read(result_path) if result_path.is_file() else {}
            if result and result.get("case") != case:
                raise ValueError("Result identity mismatch")
            reviews = read(review_path) if review_path.is_file() else []
            telemetry = summarize_events(reviews)
            rows.append({"case": case, "arm": arm, "result_present": result_path.is_file(),
                         "reviews_present": review_path.is_file(),
                         "native_status": token(result.get("status"), STATUSES),
                         "charged_tools": number(result.get("tools")), "model_calls": number(result.get("model_calls")),
                         "tool_budget": number(mapping(plan.get("settings")).get("tools")),
                         "model_budget": number(mapping(plan.get("settings")).get("models")),
                         "pre_submit_progress":from_run(path),
                         **telemetry})
    return {"schema": 1, "scope": "post_run_label_free_diagnostic_telemetry_not_accuracy",
            "planned_runs": len(rows), "result_count": sum(r["result_present"] for r in rows),
            "review_file_count": sum(r["reviews_present"] for r in rows), "runs": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.output)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps({k: report[k] for k in ("scope", "planned_runs", "result_count", "review_file_count")}))
