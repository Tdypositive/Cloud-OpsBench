"""Select the evidence and stopping scope for the common entry point."""

from dataclasses import replace
from functools import partial
import json

from asrs_quota_conditions import evaluate, trace
from asrs_decision import decide
from asrs_runtime_plan import registered_plan, execute_planned_read
from cdea_actions import select_check, validated_arguments
from observation_helpers import action_key


def snapshot_hooks(engine, *, strict=False, bml_ablation=False):
    if strict and bml_ablation:
        raise ValueError("Strict and BML ablation policies are mutually exclusive")
    acceptance_policy = "bml_ablation" if bml_ablation else "strict"
    rules = engine.component.load_rules()
    base = engine.component.ComponentASRS
    options = dict(component_rules=rules, controller_route=True, template_route=True, workload_route=True)
    if not strict and not bml_ablation:
        return partial(base, **options)

    from claim_integration import ClaimHooks
    from numbered_review import ReviewPacket
    from shared_gap_loop import append_observation
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_gaps import Gap, plan as gap_plan
    from cdea import Action

    class StrictSnapshotASRS(base):
        """Scope-limited experimental gate over real benchmark observations."""
        def after_action(self, state, step):
            if step.action_type != "submit" or step.error:
                return super().after_action(state, step)
            hold = ClaimHooks.hold
            packet = ReviewPacket.from_draft(self.ledger, step.action_input)
            lead = packet.candidates[packet.lead]
            event = {"round": step.step_id, "draft": step.action_input, "scope": self.settings.goal,
                     "lead_candidate": lead, "review_attempts": [], "asrs_policy": "bml_ablation" if bml_ablation else "strict_snapshot",
                     "strict_followups": [], "runtime_plans": []}
            self.events.append(event)
            if self.agent.remaining <= 0:
                return hold(state, step, event, "max_steps", "The shared model budget cannot fund review.")
            review, _ = self.request_review(state, packet, event)
            if review is None:
                status = "run_failure" if state.stop_reason == "run_failure" else "format_incomplete"
                return hold(state, step, event, status, "The numbered review could not be validated.")
            event.update(verdict=review["verdict"], evidence=review["evidence"],
                         reviewed_candidate=packet.candidates[review["candidate_id"]])
            proposed = f"{lead['root_cause']}@{lead['fault_object']}"
            attempted = set()
            try:
                while True:
                    evaluated = evaluate_snapshot_candidates(self.ledger, packet.candidates.values(), engine.component, rules)
                    candidates = [candidate for candidate, _ in evaluated]
                    event["asrs_conditions"] = [details for _, details in evaluated]
                    lead_candidate, details = next((candidate, info) for candidate, info in evaluated
                                                   if candidate.identity == proposed)
                    event["candidate_universe"] = "draft_plus_observed_supported_validator_families_not_exhaustive"
                    # Only validator-generated checks for the lead are eligible.
                    # A refuted or conflicting condition cannot be repaired by
                    # reading the same source again.
                    checks = details["next_checks"] if not any(
                        f in ("refuted", "conflict") for f in lead_candidate.conditions.values()) else []
                    _, admitted = select_check(checks, self.ledger, self.registry)
                    wires = {}
                    for row in admitted:
                        args = validated_arguments(row["tool"], row["arguments"], self.registry, self.ledger.namespace)
                        if args is not None:
                            key = json.dumps([row["tool"], args], sort_keys=True)
                            wires[key] = {"tool": row["tool"], "arguments": args}
                    together = details.get("all_next_checks_required", False)
                    if together:
                        # A rejected member of a required read set cannot be
                        # silently dropped to create an apparently viable plan.
                        complete = len(wires) == len(checks)
                        moves = [Action(key, frozenset({"verify:read:" + key})) for key in wires] if complete else []
                        goals = [Gap("verify:read:" + key, "missing") for key in wires] if complete else [Gap("verify:incomplete_read_set", "missing")]
                    else:
                        moves = [Action(key, frozenset({"verify:snapshot_controller"})) for key in wires]
                        goals = [Gap("verify:snapshot_controller", "missing")]
                    plan = gap_plan(goals, (), moves, attempted, max(0, self.tools.remaining),
                                    strategy=self.settings.acquisition, required_together=together)
                    event["runtime_plan"] = plan
                    event["runtime_plans"].append(plan)
                    action = wires.get(plan["selected"])
                    result = decide(candidates, scope="snapshot", proposed=proposed, format_valid=True,
                                    remaining_tools=max(0, self.tools.remaining),
                                    remaining_models=max(0, self.agent.remaining),
                                    next_action=action, next_action_model_cost=2,
                                    acceptance_policy=acceptance_policy)
                    event["asrs_decision"] = result
                    if result["decision"] != "continue":
                        break
                    attempted.add(plan["selected"])
                    read = execute_planned_read(self.ledger, self.tools, action, append=append_observation)
                    event["strict_followups"].append({"decision_before": result, **read})
                    if read["status"] != "read":
                        result = dict(result, decision="abstain", next_action=None, reason="automatic_read_not_executed")
                        event["asrs_decision"] = result
                        break
            except Exception as exc:
                event["asrs_error"] = type(exc).__name__
                return hold(state, step, event, "abstain", "Strict snapshot evidence validation failed.")
            if result["decision"] == "accept":
                if event["strict_followups"]:
                    event["asrs_decision"] = dict(result, decision="continue", reason="fresh_review_required")
                    self.pending = {"reason": "New observations require a fresh draft and review."}
                    return hold(state, step, event, "continue", self.pending["reason"])
                if review["verdict"] == "supported" and review["candidate_id"] == lead["id"]:
                    event.update(decision="accept", verification=("local_bml_ablation" if bml_ablation else "strict_snapshot"),
                                 reason=result["reason"])
                    return step
                event["asrs_decision"] = dict(result, decision="abstain", reason="review_guard")
            return hold(state, step, event, "abstain", "Strict snapshot ASRS: " + event["asrs_decision"]["reason"])

    return partial(StrictSnapshotASRS, **options)


def incident_hooks(engine, *, legacy=False, strict=False):
    if legacy and strict:
        raise ValueError("Historical and strict ASRS modes are mutually exclusive")
    if legacy:
        return engine.target.CanonicalQuotaASRS
    receipts = engine.receipts

    if strict:
        from claim_integration import ClaimHooks
        from numbered_review import ReviewPacket
        from shared_gap_loop import append_observation

        class StrictQuotaASRS(receipts.ReceiptASRS):
            """Apply the four-condition gate at the actual submit boundary.

            Scope is the request-window Pod quota candidate only. Historical
            negative propositions are not certified positive RCA diagnoses.
            Selected reads use the same guarded tool executor and evidence ledger.
            A changed ledger requires independent reassessment and fresh review.
            """

            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
                self.strict_suggested = set()

            def after_action(self, state, step):
                if step.action_type != "submit" or step.error:
                    return super().after_action(state, step)
                # Use the common hold directly: inherited fallback policies
                # must not convert a strict rejection into an accepted submit.
                hold = ClaimHooks.hold
                payload = step.action_input
                namespace = f"namespace/{self.ledger.namespace}"
                fault = receipts.quota.FAULT
                predictions = [row | {"fault_object": namespace}
                               if row["root_cause"] == fault and row["fault_object"] == self.ledger.namespace
                               else row for row in payload["top_3_predictions"]]
                if predictions != payload["top_3_predictions"]:
                    payload = payload | {"top_3_predictions": predictions}
                    step = replace(step, action_input=payload, final_answer=json.dumps(payload))
                packet = ReviewPacket.from_draft(self.ledger, payload)
                lead = packet.candidates[packet.lead]
                event = {"round": step.step_id, "lead_candidate": lead, "draft": payload,
                         "scope": self.settings.goal, "review_attempts": [], "asrs_policy": "strict"}
                self.events.append(event)
                if self.agent.remaining <= 0:
                    return hold(state, step, event, "max_steps", "The shared model budget cannot fund review.")
                review, _ = self.request_review(state, packet, event)
                if review is None:
                    status = "run_failure" if state.stop_reason == "run_failure" else "format_incomplete"
                    return hold(state, step, event, status, "The numbered review could not be validated.")
                event.update(verdict=review["verdict"], evidence=review["evidence"],
                             reviewed_candidate=packet.candidates[review["candidate_id"]])
                proposed = f"{lead['root_cause']}@{lead['fault_object']}"
                automatic_reads = event["strict_followups"] = []
                try:
                    while True:
                        evaluated = evaluate(self.ledger, receipts.quota, receipts.admission_receipts)
                        candidate, _ = evaluated
                        details = trace(self.ledger, receipts.quota, receipts.admission_receipts, evaluated=evaluated)
                        event["asrs_conditions"] = details
                        actual = self.assess_current(self.ledger)
                        event["scope_finding"] = {"status": actual.status, "details": actual.proof}
                        plan = registered_plan(
                            self.ledger, receipts.quota, self.registry, actual, details, self.tools.remaining,
                            select_check=select_check, validated_arguments=validated_arguments, action_key=action_key)
                        plan["mode"] = "strict_auto"
                        event["runtime_plan"] = plan
                        next_action = plan["selected_action"] if proposed == candidate.identity else None
                        signature = (json.dumps([next_action["tool"], next_action["arguments"]], sort_keys=True)
                                     if next_action else None)
                        if signature in self.strict_suggested:
                            next_action = None
                        result = decide([candidate], scope="incident", proposed=proposed, format_valid=True,
                                        remaining_tools=max(0, self.tools.remaining),
                                        remaining_models=max(0, self.agent.remaining),
                                        next_action=next_action, next_action_model_cost=2)
                        event["asrs_decision"] = result
                        if result["decision"] != "continue":
                            break
                        self.strict_suggested.add(signature)
                        read = execute_planned_read(self.ledger, self.tools, next_action, append=append_observation)
                        automatic_reads.append({"decision_before": result, "conditions_before": details, **read})
                        if read["status"] != "read":
                            result = dict(result, decision="abstain", next_action=None,
                                          reason="automatic_read_not_executed")
                            event["asrs_decision"] = result
                            break
                except Exception as exc:
                    event["asrs_error"] = type(exc).__name__
                    return hold(state, step, event, "abstain", "Strict evidence validation failed.")
                if result["decision"] == "accept" and automatic_reads:
                    # The previous review did not have access to these new observations.
                    # Never accept a changed evidence state using that stale review.
                    event["asrs_decision"] = dict(result, decision="continue", reason="fresh_review_required")
                    self.pending = {"reason": "The independent evidence changed. Submit a fresh draft for review.",
                                    "new_observations": [{"receipt": read["receipt"],
                                        "observation": self.ledger.raw(read["receipt"]["step"])}
                                        for read in automatic_reads if read["status"] == "read"]}
                    return hold(state, step, event, "continue", self.pending["reason"])
                if result["decision"] == "accept":
                    if details["issues"] or actual.status != "supported" or review["verdict"] != "supported" or review["candidate_id"] != lead["id"]:
                        event["asrs_decision"] = dict(result, decision="abstain", reason="independent_or_review_guard")
                        return hold(state, step, event, "abstain", "Independent proof or review did not qualify the proposal.")
                    return self.submit_verified(step, event, actual)
                return hold(state, step, event, "abstain", "Strict ASRS: " + result["reason"])

        return partial(StrictQuotaASRS, reuse=True)

    class ShadowQuotaASRS(receipts.ReceiptASRS):
        """Log independent conditions at the actual assessment boundary; do not alter stopping."""

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            original = self.assess_current

            def assess_with_trace(ledger):
                finding = original(ledger)
                if self.events:
                    try:
                        details = trace(ledger, receipts.quota, receipts.admission_receipts)
                    except Exception as exc:
                        # A diagnostic-only observer must not change the frozen stopping policy.
                        details = {"trace_error": type(exc).__name__}
                    if "trace_error" not in details and hasattr(self, "registry") and hasattr(self, "tools"):
                        try:
                            from claim_review import action_key, select_check, validated_arguments
                            from asrs_runtime_plan import registered_plan
                            details["runtime_plan"] = registered_plan(
                                ledger, receipts.quota, self.registry, finding, details, self.tools.remaining,
                                select_check=select_check, validated_arguments=validated_arguments, action_key=action_key)
                        except Exception as exc:
                            details["runtime_plan_error"] = type(exc).__name__
                    self.events[-1].setdefault("asrs_shadow", []).append(details)
                return finding

            self.assess_current = assess_with_trace

    return partial(ShadowQuotaASRS, reuse=True)
