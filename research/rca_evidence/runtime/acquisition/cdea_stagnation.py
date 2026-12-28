"""One evidence synthesis handoff for an exhausted, unchanged CDEA question."""
from hashlib import sha256
import json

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


def _handoff_rows(questions, stalled, observed, evaluated, *, facts=()):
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
        if key not in pending:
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
    return pending


def synthesis_handoff(questions, stalled, observed, evaluated, delivered, *, limit=3, facts=()):
    """Historical one-shot view for standalone projection callers."""
    pending = _handoff_rows(questions, stalled, observed, evaluated, facts=facts)
    ready = [(key, row) for key, row in pending.items() if key not in delivered]
    selected = ready[:limit]
    delivered.update(key for key, _ in selected)
    if not selected:
        return None
    return dict(comparisons=[row for _, row in selected], omitted=len(ready)-len(selected),
                frontier="no_current_admitted_cdea_option_not_exhaustive_of_native_methods",
                task=TASK)


RECOVERY_TASK = (
    "The previous response did not match the native action format. Use the existing "
    "Thought, Action and Action Input fields, with exactly one action. These gaps "
    "are still unresolved; do not reinterpret missing observations as evidence."
)


def _digest(value):
    return sha256(value.encode()).hexdigest()


class HandoffLifecycle:
    """Per-diagnosis advisory state bound to the originating native request.

    Scope is the five-field diagnostic question and one specific predicate.
    It has no execution, promotion, verdict or stopping authority. Native
    result status is never used as a proxy for an independently verified
    observation. One invalid original response allows one compact reminder,
    carried by an already existing request (not a retry or extra call).
    """

    def __init__(self):
        self.records = {}
        self.prepared = None
        self.bound = None
        self.events = []
        self.recovery_due = {}

    @staticmethod
    def _record_key(key, row):
        scope, revision = key
        missing = row.get("unavailable_in_validated_planner")
        predicates = tuple(sorted(missing)) if isinstance(missing, dict) and missing else ("comparison",)
        for predicate in predicates:
            # For planner-unknown measurements the scope and unavailable
            # predicate define the gap; changing placement, a file listing
            # or any other proxy cannot create a new evidence epoch.
            epoch = "no_validated_acquisition_path" if isinstance(missing, dict) and predicate in missing else revision
            yield scope, predicate, epoch

    @staticmethod
    def _ref(key):
        return _digest(json.dumps(key, separators=(",", ":")))[:20]

    def prepare(self, step_id, questions, stalled, observed, evaluated, *, empty_frontier, facts=(), limit=3):
        # No side effect on the original diagnosis if a request was not
        # observed or an alternative native caller skipped a callback.
        if self.bound is not None:
            prior, _, old = self.bound
            self._unverified(prior,old,"native_outcome_unverified")
            self.bound = None
        if self.prepared is not None:
            prior, old = self.prepared
            self._unverified(prior,old,"delivery_unverified")
            self.prepared = None
        rows = _handoff_rows(questions, stalled, observed, evaluated, facts=facts)
        initial, recovery, omitted = [], [], 0
        selected = []
        for original, row in rows.items():
            unknown = row.get("unavailable_in_validated_planner")
            if not empty_frontier and not isinstance(unknown, dict):
                continue
            keys = list(self._record_key(original, row))
            retries = [k for k in keys if self.recovery_due.get(k) == step_id]
            unsent = [k for k in keys if k not in self.records]
            if retries:
                recovery.append((retries, dict(scope=row["scope"], basis_refs=row["basis_refs"],
                    gaps=[k[1] for k in retries], ids=[self._ref(k) for k in retries])))
            if unsent and empty_frontier:
                if len(initial) < limit:
                    initial.append(dict(row, ids=[self._ref(k) for k in unsent]))
                    selected.extend((k, False) for k in unsent)
                else:
                    omitted += 1
        for keys, _ in recovery[:limit]:
            selected.extend((k, True) for k in keys)
        scheduled = {k for k, retry in selected if retry}
        for key, due in list(self.recovery_due.items()):
            if due <= step_id:
                if key not in scheduled:
                    self.records[key] = "format_recovery_not_current"
                    self.events.append(dict(step=step_id, id=self._ref(key), state=self.records[key]))
                self.recovery_due.pop(key)
        if selected:
            self.prepared = (step_id, selected)
        return (
            dict(comparisons=initial, omitted=omitted,
                 frontier="no_current_admitted_cdea_option_not_exhaustive_of_native_methods", task=TASK)
            if initial else None,
            dict(unresolved=[row for _, row in recovery[:limit]], task=RECOVERY_TASK) if recovery else None,
        )

    def _unverified(self, step_id, selected, state):
        for key, _ in selected:
            self.records[key] = state
            self.events.append(dict(step=step_id,id=self._ref(key),state=state))

    def bind_prompt(self, step_id, prompt):
        if self.prepared is None:
            return
        prepared_step, selected = self.prepared
        self.prepared = None
        if (step_id != prepared_step or not isinstance(prompt,str)
                or any(json.dumps(self._ref(key)) not in prompt for key, _ in selected)):
            self._unverified(prepared_step,selected,"delivery_unverified")
            return
        self.bound = (step_id, _digest(prompt), selected)
        for key, recovery in selected:
            state = "format_recovery_sent" if recovery else "sent"
            self.records[key] = state
            self.events.append(dict(step=step_id, id=self._ref(key), state=state))

    def observe(self, step):
        if self.bound is None:
            return
        step_id, digest, selected = self.bound
        self.bound = None
        if step.step_id != step_id or not isinstance(step.prompt,str) or _digest(step.prompt) != digest:
            self._unverified(step_id,selected,"native_outcome_unverified")
            return
        for key, recovery in selected:
            # The native harness also uses "invalid" for an exception raised
            # before any model response. That is an execution failure, not
            # evidence of malformed model output and not a recovery trigger.
            error = getattr(step, "error", None)
            if step.action_type == "invalid" and isinstance(error, str) and error.startswith("ModelRunner error:"):
                state = "native_execution_failure_not_protocol"
            elif step.action_type == "invalid":
                state = "invalid_after_format_recovery" if recovery else "needs_format_recovery"
                if not recovery:
                    self.recovery_due[key] = step_id + 1
            elif step.action_type in {"tool", "internal", "submit"}:
                state = "native_response_gap_not_resolved_by_protocol"
            else:
                state = "native_response_unclassified"
            self.records[key] = state
            self.events.append(dict(step=step_id, id=self._ref(key), state=state))


class StalledReadFeedback:
    """One receipt-specific reminder per unchanged, already delivered comparison."""

    def __init__(self):
        self.previous = None
        self.sent = set()

    def update(self, life, questions, stalled, observed, evaluated, recent, *, eligible, facts=()):
        previous, self.previous = self.previous, None
        if not eligible or len(recent) != 1 or len(stalled) != 1:
            return
        action, = recent
        effect = action["effect"]
        outcome = effect["outcome"]
        if (action["ref"] <= 0 or effect.get("conflicts") or effect.get("lost")
                or outcome not in {"no_tracked_diagnostic_effect", "unavailable"}
                or (outcome != "unavailable" and action["ref"] not in observed)):
            return
        rows = _handoff_rows(questions, stalled, observed, evaluated, facts=facts)
        if len(rows) != 1:
            return
        (key, row), = rows.items()
        missing = row["unavailable_in_validated_planner"]
        if not isinstance(missing, dict) or not missing:
            return
        keys = tuple(life._record_key(key, row))
        if not all(life.records.get(k) == "native_response_gap_not_resolved_by_protocol" for k in keys):
            return
        identity = (key, tuple(sorted(missing)))
        if identity in self.sent:
            return
        read = dict(step=action["ref"], tool=action["tool"], outcome=outcome)
        if not previous or previous[0] != identity or previous[1]["step"] >= read["step"]:
            self.previous = identity, read
            return
        self.sent.add(identity)
        packet = dict(scope=row["scope"], checks=[previous[1], read], unresolved=sorted(missing),
                    task="These checks left the comparison unchanged. Unavailable data exclude nothing. "
                         "Compare the strongest competing locations and mechanisms using the cited evidence. "
                         "Before another read, identify a result it can measure that would change that comparison "
                         "or a separate evidence-backed question. Otherwise synthesize the existing evidence "
                         "and its limits. Keep the original action protocol.")
        # Experimental presentation only. The default online path does not
        # opt in after the matched live suffix failed to improve localization.
        if facts:
            comparison = location_evidence(row)
            if comparison:
                packet["location_evidence"] = comparison
        return packet


def location_evidence(row):
    """Join complete same-window measurements to unambiguous displayed placements."""
    signals = row.get("same_window_signals") or {}
    placement = row.get("displayed_placement") or {}
    if (not signals or signals.get("omitted") or not placement.get("refs")
            or signals["window"] != row["scope"].get("window")):
        return
    groups = {}
    def group(node):
        return groups.setdefault(node, dict(service_latency_ms=[], tcp_retransmission=[]))

    latency = signals["service_latency_not_network_rtt"]
    retrans = signals["node_retransmission_not_loss_rate"]
    if not latency or not retrans:
        return
    measured = {x["target"] for x in latency}
    if measured != set(row["aggregate_context"]["slow_services"]):
        return
    if {x["target"] for x in retrans} != set(row["aggregate_context"]["retransmission_signals"]):
        return
    for x in latency:
        nodes = placement["app_nodes"].get(x["target"], [])
        if len(nodes) != 1:
            return
        group(nodes[0])["service_latency_ms"].append(
            [x["target"], x["quantile"], x["normal"], x["current"], x["ref"]])
    for x in retrans:
        group(x["target"])["tcp_retransmission"].append([x["normal"], x["current"], x["ref"]])
    if len(groups) < 2:
        return
    return dict(placement_refs=placement["refs"], by_node=groups,
                columns="Service and quantile where applicable, baseline, current, receipt.",
                limits="An empty list means no indexed measurement, not a healthy node. Placement is a "
                       "snapshot. Service latency is not RTT. TCP retransmissions can reflect delay or "
                       "loss and can be observed at the peer. Neither channel identifies the fault origin.",
                task="For each location compare what delay and loss would explain across both channels. "
                     "Check whether the retransmitting endpoint could be reacting to a remote impairment. "
                     "Also test whether a slow workload is downstream of another fault. Do not choose by "
                     "alert prominence, counts or placement alone. Preserve ambiguity without path evidence.")
