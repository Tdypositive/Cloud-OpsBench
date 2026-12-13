"""One evidence synthesis handoff for an exhausted, unchanged CDEA question."""
from native_progress import QUESTION_FIELDS, question_key, question_signature

TASK = (
    "In the existing Thought, synthesize this comparison before choosing the next action: "
    "state what the listed receipts support, which alternatives are still compatible, "
    "and the missing observation that would distinguish them. If none has a validated path, "
    "retain that uncertainty. Do not treat a new object, file or service name as new diagnostic evidence. "
    "Before proposing a new check as discriminating, identify the supported scope or receipt, "
    "the alternatives (which may coexist), and two different observable results that would "
    "change their relative support. Check that the tool can observe the required result. "
    "Context-only checks remain available for an independently grounded question; "
    "say what separate question they address, or synthesize the evidence already obtained. "
    "This does not require, forbid, or validate Submit. Keep the original output protocol."
)


def capability_boundary(observability):
    """Known tool channels are not substitutes for a missing direct observation."""
    unavailable = sorted(key for key, state in observability.get("direct_discriminators", {}).items()
                         if state == "no_validated_acquisition_path")
    if not unavailable:
        return None
    return {
        "unavailable_in_validated_planner": unavailable,
        "context_only_for_these_discriminators": {
            tool: channel for tool, channel in sorted(observability.get("context_channels", {}).items())
        },
        "unmodeled_registered_tools": sorted(observability.get("unmodeled_registered_tools", [])),
        "required_for_a_discriminating_check": [
            "same_scope_or_independent_receipt", "alternatives_compared",
            "distinct_observable_results_that_change_relative_support", "validated_tool_capability",
        ],
        "absence_in_native_tools_not_inferred": True,
    }


def scoped_stalls(questions, stalled):
    """Resolve a legacy bare goal only for one distinct, currently tracked scope."""
    current = {question_key(q) for q in questions if q.get("log_input_status") not in
               ("observed_for_comparison", "attempted_unavailable")}
    exact = current.intersection(stalled)
    for goal in stalled:
        if isinstance(goal, str):
            matches = {key for key in current if key[0] == goal}
            if len(matches) == 1:
                exact.update(matches)
    return exact


def synthesis_handoff(questions, stalled, observed, evaluated, delivered, *, limit=3, facts=()):
    """Recognize a scoped state, not a receipt counter or resource ceiling.

    Re-arm an already delivered scope only on a new substantive comparison
    state. Repeated/unrelated reads, interleaving or a registry label alone
    cannot establish a distinction. Bound output without retiring omitted
    scopes. A caller must have established both stall and empty frontier.
    """
    pending = {}
    # An M/L verdict or a binding conflict can change the comparison.
    # A new name with only B or Unknown does not resolve a competing cause.
    materially_evaluated = [(c, info) for c, info in evaluated
                            if c.binding.verdict == "conflict"
                            or any(c.conditions[k] != "unknown" for k in "ML")]
    active = scoped_stalls(questions, stalled)
    for q in questions:
        if question_key(q) not in active:
            continue
        refs = sorted(set(q.get("basis_refs", ())))
        if not refs or not set(refs) <= observed:
            continue
        scope = {k:q[k] for k in QUESTION_FIELDS if q.get(k) is not None}
        observation = q.get("observability", {})
        direct = observation.get("direct_discriminators", {})
        boundary = {k:v for k,v in direct.items() if v == "no_validated_acquisition_path"}
        # Listing/source coverage can be useful context but is not a new
        # discriminating result. Independent scoped B/M/L still counts.
        state = question_signature({k:v for k,v in q.items() if k != "source_input_status"}, materially_evaluated)
        key = (question_key(q), state)
        if key not in delivered:
            row = dict(scope=scope, basis_refs=refs,
                       unavailable_in_validated_planner=boundary or "not_established")
            capability = capability_boundary(observation)
            if capability is not None:
                row["capability_boundary"] = capability
            # Separate observed aggregate scopes and displayed placement;
            # none identifies a failed request, a path metric or an origin.
            if q.get("latency_scopes") or q.get("retransmission_scopes"):
                row["aggregate_context"] = dict(slow_services=q.get("latency_scopes", []),
                                                retransmission_signals=q.get("retransmission_scopes", []))
                from cdea_latency_contrast import app_node_context
                contrast = app_node_context(q, facts, observed)
                if contrast:
                    row["same_window_signals"] = contrast
                placement = q.get("placement", {})
                placed_refs = set(placement.get("basis_refs", ()))
                if placed_refs and placed_refs <= observed and not placement.get("conflicting_pod_count"):
                    row["displayed_placement"] = dict(app_nodes=placement["app_nodes"],
                                                      refs=sorted(placed_refs))
            pending[key] = row
    selected = list(pending.items())[:limit]
    delivered.update(key for key,_ in selected)
    if not selected:
        return None
    return dict(comparisons=[row for _,row in selected], omitted=len(pending)-len(selected),
                frontier="no_current_admitted_cdea_option_not_exhaustive_of_native_methods",
                task=TASK)
