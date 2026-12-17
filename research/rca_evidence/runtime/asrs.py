"""Select the evidence and stopping scope for the common entry point."""

from dataclasses import replace
from functools import partial
import json

from asrs_quota_conditions import evaluate, trace
from asrs_decision import decide
from asrs_runtime_plan import (registered_plan, execute_planned_read, execution_limited,
                               dispatch_review, dispatch_continuation)
from cdea_actions import select_check, validated_arguments
from observation_helpers import action_key
from asrs_review_boundary import (comparison_refs, exact_snapshot, incident_basis_refs,
                                  numbered_verdict, packet_current, refs_current, review_ticket,
                                  revision_epoch, stop_review_state)


def snapshot_hooks(engine, *, strict=False, bml_ablation=False, autonomous=False, graded_bounded=False, observable=False, semantic_assisted=False, automatic_acquisition=True, native_isolation=False, best_effort=False, adaptive_review=False, joint_review=False, bounded_code_review=False, selective_review=False):
    if type(selective_review) is not bool or (selective_review and not bounded_code_review):
        raise ValueError("Selective review requires bounded ASRS")
    if type(bounded_code_review) is not bool or (bounded_code_review and not joint_review):
        raise ValueError("Bounded code review requires joint ASRS")
    if type(joint_review) is not bool or (joint_review and not adaptive_review):
        raise ValueError("Joint review requires adaptive ASRS")
    if type(adaptive_review) is not bool or (adaptive_review and not best_effort):
        raise ValueError("Adaptive review requires ranked native ASRS")
    if type(best_effort) is not bool or (best_effort and not native_isolation):
        raise ValueError("Ranked stopping requires native observable ASRS")
    if sum((strict, bml_ablation, autonomous, graded_bounded, observable)) > 1:
        raise ValueError("Snapshot acceptance policies are mutually exclusive")
    if semantic_assisted and not observable:
        raise ValueError("Semantic assisted stopping requires observable mode")
    if not automatic_acquisition and not observable:
        raise ValueError("Model-directed acquisition isolation requires observable ASRS")
    graded_bounded = graded_bounded or observable
    acceptance_policy = "bml_ablation" if bml_ablation else "strict"
    rules = engine.component.load_rules()
    base = engine.component.ComponentASRS
    options = dict(component_rules=rules, controller_route=True, template_route=True, workload_route=True)
    if native_isolation:
        if not observable or not semantic_assisted:
            raise ValueError("Native isolation is for the active observable ASRS arm")
        from harness.hooks import HarnessHooks
        from numbered_integration import NumberedReviewHooks

        class NativeEvidenceHooks(HarnessHooks):
            """No inherited acquisition/feedback routes or historical Advisor."""
            def __init__(self, ledger, tools, agent, registry, tool_description, *,
                         settings, review_model, **unused):
                self.ledger,self.tools,self.agent,self.registry = ledger,tools,agent,registry
                self.tool_description,self.settings,self.review_model = tool_description,settings,review_model
                self.events,self.pending = [],None

            def after_action(self,state,step):
                if step.action_type=="tool":
                    self.ledger.append(step)
                return step

            def request_review(self,state,packet,event,repair=None):
                # Only already qualified terminal drafts use the focused
                # protocol. Legacy native gates and repair routes retain
                # their historical review behavior.
                gate = event.get("asrs_decision") or {}
                if (repair is None and gate.get("decision") == "accept"
                        and (event.get("native_gate_before_semantic") is not None
                             or event.get("bounded_numbered_review") is True)):
                    from focused_numbered_review import FocusedPacket,SCHEMA
                    event["final_review_protocol"]=SCHEMA
                    packet=FocusedPacket(packet)
                return NumberedReviewHooks.request_review(self,state,packet,event,repair)

        base = NativeEvidenceHooks
        options = {}
    from diagnostic_progress import bind_recovery_hook
    if autonomous:
        class AutonomousSnapshot(base):
            """Same research harness and tool history; native format-only submit."""
            def after_action(self, state, step):
                if step.action_type == "submit" and not step.error:
                    self.events.append({"round": step.step_id, "decision": "accept",
                                        "asrs_policy": "autonomous_format_only",
                                        "review_attempts": [], "draft": step.action_input})
                    return step
                return super().after_action(state, step)
        return bind_recovery_hook(partial(AutonomousSnapshot, **options))
    if not strict and not bml_ablation and not graded_bounded:
        return bind_recovery_hook(partial(base, **options))

    from claim_integration import ClaimHooks
    from numbered_review import ReviewPacket
    from shared_gap_loop import append_observation
    from asrs_snapshot import evaluate_snapshot_candidates
    from snapshot_read_plan import snapshot_read_plan
    from semantic_shadow import shadow_enabled

    class StrictSnapshotASRS(base):
        """Scope-limited experimental gate over real benchmark observations."""
        def __init__(self, *args, **kwargs):
            view = kwargs.get("review_model")
            self._semantic_review_view = getattr(view, "model", None)
            self._numbered_review_requests = set()
            super().__init__(*args, **kwargs)

        def assess_numbered_review(self, state, step, packet, event, gate, purpose, refs, draft_snapshot):
            key, exact = review_ticket(self.ledger, state, step.action_input, packet, gate, purpose, refs)
            event["numbered_review_boundary"] = {
                "purpose": purpose, "packet_fingerprint": exact,
                "scope": gate.get("qualification"), "outcome": "pending",
                "independent_evidence_added": False,
            }
            record = event["numbered_review_boundary"]
            lead = packet.candidates[packet.lead]
            if (exact_snapshot(self.ledger, state, step.action_input) != draft_snapshot
                    or gate.get("proposed") != f"{lead['root_cause']}@{lead['fault_object']}"
                    or not refs_current(self.ledger, refs)
                    or not packet_current(packet, ReviewPacket.from_draft(self.ledger, step.action_input))):
                record["outcome"] = "stale_at_entry"
                return "stale_at_entry"
            if key in self._numbered_review_requests:
                record["outcome"] = "already_assessed"
                return "already_assessed"
            # Reserve immediately before the actual request, not before an
            # executor budget check, and never silently retry a failed check.
            if self.agent.remaining <= 0:
                record["outcome"] = "not_dispatched"
                return None
            self._numbered_review_requests.add(key)
            requested = dispatch_review(self, state, packet, event)
            if requested is None:
                self._numbered_review_requests.discard(key)
                record["outcome"] = "not_dispatched"
                return None
            reply, _ = requested
            attempts = event["review_attempts"]
            fresh = exact == review_ticket(self.ledger, state, step.action_input, packet, gate, purpose, refs)[1]
            outcome = numbered_verdict(reply, lead_id=packet.lead,
                attempt=attempts[-1] if attempts else None,
                transport_failed=state.stop_reason == "run_failure", fresh=fresh)
            # A valid transport/parse alone is not a usable evidence judgment;
            # stale replies and failures never become adjudication telemetry.
            if outcome in {"agrees", "different_candidate", "disagrees", "unresolved"}:
                reviewed = packet.candidates.get(reply["candidate_id"])
                if reviewed is None:
                    outcome = "invalid"
                else:
                    event.update(verdict=reply["verdict"], evidence=reply["evidence"],
                                 reviewed_candidate=reviewed)
            record["outcome"] = outcome
            if outcome in {"transport_failure", "incomplete", "invalid"}:
                event["review_execution_failure"] = {
                    "status": outcome, "outcome": "run_failure" if outcome == "transport_failure" else "format_incomplete",
                    "native_acceptance_authorized": False,
                }
            return outcome

        def after_action(self, state, step):
            if step.action_type != "submit" or step.error:
                return super().after_action(state, step)
            hold = ClaimHooks.hold
            packet = ReviewPacket.from_draft(self.ledger, step.action_input)
            draft_snapshot = exact_snapshot(self.ledger, state, step.action_input) if graded_bounded else None
            lead = packet.candidates[packet.lead]
            event = {"round": step.step_id, "draft": step.action_input, "scope": self.settings.goal,
                     "lead_candidate": lead, "review_attempts": [], "asrs_policy": "observable_sufficient" if observable else "graded_bounded" if graded_bounded else "bml_ablation" if bml_ablation else "strict_snapshot",
                     "strict_followups": [], "runtime_plans": []}
            if not automatic_acquisition:
                event["acquisition_control"] = "native_agent_only"
            if semantic_assisted:
                event["experimental_stop_policy"] = ("selective_observable_v1" if selective_review else
                    "bounded_observable_v1" if bounded_code_review else
                    "joint_observable_v1" if joint_review else
                    "adaptive_observable_v1" if adaptive_review else
                    "ranked_observable_v1" if best_effort else "observable_semantic_assisted_v1")
            self.events.append(event)
            review = None
            # Preserve strict/BML historical sequencing. For graded stopping,
            # independent eligibility is evaluated before paying for review.
            # An early supported model opinion cannot discharge B/M/L/X.
            if not graded_bounded:
                requested = dispatch_review(self, state, packet, event)
                if requested is None:
                    return execution_limited(hold, state, step, event, "review")
                review, _ = requested
                if review is None:
                    status = "run_failure" if state.stop_reason == "run_failure" else "format_incomplete"
                    return hold(state, step, event, status, "The numbered review could not be validated.")
                event.update(verdict=review["verdict"], evidence=review["evidence"],
                             reviewed_candidate=packet.candidates[review["candidate_id"]])
            proposed = f"{lead['root_cause']}@{lead['fault_object']}"
            if selective_review:
                import asrs_selective as selective
                from performance_semantic_review import digest
                draft_id = digest(step.action_input)
                def fresh():
                    return (not event["strict_followups"] and not event["review_attempts"]
                            and draft_id == digest(step.action_input)
                            and draft_snapshot == exact_snapshot(self.ledger, state, step.action_input)
                            and selective.current_identity(step.action_input,lead) == proposed)
                binding_refresh_snapshot = None
                def fresh_for_semantic():
                    return (fresh() or (
                        binding_refresh_snapshot is not None and not event["review_attempts"]
                        and draft_id == digest(step.action_input)
                        and binding_refresh_snapshot == exact_snapshot(self.ledger, state, step.action_input)
                        and selective.current_identity(step.action_input,lead) == proposed))
                def finish_selected(reason):
                    event.update(decision="accept",verification=result["qualification"],
                                 reason=result["reason"],review_phase=reason)
                    event["selective_stop"]=selective.receipt(event,reason)
                    event["stop_transitions"].append(dict(action="accept",reason=reason,
                                                          minimum_tools=0,minimum_models=0))
                    return step
            attempted = set()
            if graded_bounded:
                from asrs_stop import choose, Action
                event["stop_transitions"] = []
                def transition(gate, **kwargs):
                    choice = choose(gate, adaptive_review=adaptive_review, **kwargs)
                    event["stop_transitions"].append(choice.report())
                    return choice
            try:
                while True:
                    evaluated = (evaluate_snapshot_candidates(self.ledger, packet.candidates.values(), engine.component, rules, observable=True)
                                 if observable else evaluate_snapshot_candidates(self.ledger, packet.candidates.values(), engine.component, rules))
                    if best_effort:
                        from asrs_node_scope import assess_nodes
                        evaluated = assess_nodes(self.ledger, evaluated, proposed)
                    candidates = [candidate for candidate, _ in evaluated]
                    event["asrs_conditions"] = [details for _, details in evaluated]
                    event["candidate_universe"] = "draft_plus_observed_supported_validator_families_not_exhaustive"
                    if automatic_acquisition:
                        plan, action = snapshot_read_plan(
                            evaluated, proposed, self.ledger, self.registry, attempted,
                            None, self.settings.acquisition,
                            investigate_competitors=not bml_ablation, include_material_rivals=graded_bounded,
                            multi_candidate=graded_bounded,
                            include_semantic_sources=observable and shadow_enabled(),
                            material_only=observable and native_isolation)
                    else:
                        # ASRS may assess competition obligations, but must
                        # never invoke CDEA/Direct Fill selection or dispatch
                        # a read in the acquisition-disabled experimental arm.
                        from asrs_competition_plan import competition_gaps
                        competition = competition_gaps(evaluated,proposed,self.ledger,
                            self.registry,attempted,
                            include_material=True, material_only=observable and native_isolation)
                        plan = {"selected":None,"acquisition_control":"native_agent_only",
                                "competition_gaps":competition,"candidate_read_sets":[]}
                        action = None
                    event["runtime_plan"] = plan
                    event["runtime_plans"].append(plan)
                    if graded_bounded:
                        from asrs_state import snapshot_state
                        event["candidate_state"] = snapshot_state(evaluated, plan)
                    result = decide(candidates, scope="snapshot", proposed=proposed, format_valid=True,
                                    next_action=action,
                                    acceptance_policy=acceptance_policy)
                    if graded_bounded:
                        from asrs_bounded import graded_decide
                        result = graded_decide(evaluated, proposed=proposed, format_valid=True,
                            next_action=action, competition=plan.get("competition_gaps"),
                            observable=observable)
                    event["asrs_decision"] = result
                    if graded_bounded:
                        if (selective_review and fresh() and action is None and plan.get("selected") is None
                                and selective.direct(result) and selective.direct(graded_decide(evaluated,
                                    proposed=proposed,format_valid=True,
                                    observable=True))):
                            return finish_selected(selective.DIRECT)
                        from asrs_bounded import qualified_alternative
                        repaired = getattr(self,"_graded_repair_versions",set())
                        alternative = (qualified_alternative(evaluated,proposed,observable=observable)
                                       if result["decision"]=="abstain" and result.get("terminal_status")=="stalled"
                                       else None)
                        version = revision_epoch(self.ledger, state, alternative) if alternative else None
                        choice = transition(result,draft_fresh=not event["strict_followups"],
                            alternative=alternative,repair_used=version in repaired,
                            read_available=bool(action is not None and plan.get("selected")
                                                and plan["selected"] not in attempted))
                        if choice.action != Action.READ:
                            break
                    elif result["decision"] != "continue":
                        break
                    if not automatic_acquisition:
                        raise RuntimeError("ASRS-only arm attempted automatic acquisition")
                    attempted.add(plan["selected"])
                    read = execute_planned_read(self.ledger, self.tools, action, append=append_observation)
                    event["strict_followups"].append({"decision_before": result, **read})
                    if read["status"] == "budget":
                        return execution_limited(hold, state, step, event, "read", "tools")
                    if read["status"] != "read":
                        result = dict(result, decision="abstain", next_action=None, reason="automatic_read_not_executed")
                        event["asrs_decision"] = result
                        if graded_bounded:
                            result = dict(result,terminal_status="stalled")
                            event["asrs_decision"] = result
                            choice = transition(result,draft_fresh=False)
                        break
            except Exception as exc:
                event["asrs_error"] = type(exc).__name__
                return hold(state, step, event, "abstain", "Strict snapshot evidence validation failed.")
            if graded_bounded:
                if (choice.action == Action.ABSTAIN and observable and result.get("terminal_status") == "stalled"
                        and action is None):
                    from semantic_shadow import assess_shadow
                    for candidate, info in evaluated:
                        if candidate.identity == proposed:
                            if (selective_review and event["strict_followups"]
                                    and info.get("validator") in {"snapshot_code_defect_context","snapshot_performance_context"}
                                    and all(r.get("status")=="read" for r in event["strict_followups"])
                                    and selective.clear(result) and candidate.conditions["B"]=="supported"
                                    and not any(v in {"conflict","refuted"} for v in candidate.conditions.values())):
                                from asrs_selective import comparison_ready
                                if comparison_ready(self.ledger,candidate,info):
                                    from asrs_binding_review_refresh import binding_review_refresh
                                    refresh = binding_review_refresh(self.ledger,candidate,info,result,event["strict_followups"])
                                    if refresh is not None:
                                        binding_refresh_snapshot=exact_snapshot(self.ledger,state,step.action_input)
                                        event["binding_review_refresh"]=refresh
                                    else:
                                        event["review_phase"]="deferred_before_stale_comparison"
                                        event["asrs_decision"]=dict(result,decision="continue",next_action=None,
                                            terminal_status="need_more_evidence",reason="fresh_comparison_draft_required")
                                        event["stop_transitions"].append(dict(action="redraft",reason="fresh_comparison_draft_required",
                                            minimum_tools=0,minimum_models=2))
                                        self.pending={"reason":"New observations require a fresh draft before comparison. Inspect the new evidence and revise if warranted."}
                                        return dispatch_continuation(hold, self, state, step, event, "redraft")
                            source_enabled=bool(semantic_assisted and native_isolation)
                            if selective_review:
                                source_enabled=selective.source_review_needed(self.ledger,candidate,info,
                                    result,plan,state.metadata.get("query"))
                                if not source_enabled and info.get("validator")=="snapshot_code_defect_context":
                                    event["source_only_review"]="no_current_incident_review_path"
                            shadow = assess_shadow(state, self.ledger, candidate, info,
                                remaining_models=max(0, self.agent.remaining),
                                review_tokens=self.settings.review_tokens,
                                owner=getattr(self.agent, "model", None),
                                review=self._semantic_review_view,
                                source_hypothesis=source_enabled,
                                **({"selective":True} if selective_review else {}), **({"bounded_code_review":True} if bounded_code_review else {}))
                            if shadow is not None:
                                event["performance_semantic_shadow"] = shadow
                                if shadow.get("status") == "semantic_review_budget_exhausted":
                                    return execution_limited(hold, state, step, event, "semantic_review")
                                if shadow.get("status")=="structurally_valid_source_hypothesis":
                                    # Keep source-local indications separately from the official
                                    # prediction. No effect, comparison or acceptance is claimed.
                                    event["source_only_hypothesis"]={
                                        "packet_id":shadow["packet_id"],"indications":shadow["code_indications"],
                                        "reviewed_source_count":shadow["reviewed_source_count"],
                                        "unknown_source_count":shadow["unknown_source_count"],
                                        "scope":"source_hypotheses_without_runtime_effect_not_accepted",
                                        "native_acceptance_authorized":False}
                                from asrs_semantic_stop import assess_semantic_stop
                                semantic_ready = fresh_for_semantic() if selective_review else not event["strict_followups"]
                                qualification = assess_semantic_stop(
                                    self.ledger,candidate,info,result,plan,shadow,
                                    draft_fresh=(not event["strict_followups"] or semantic_ready),
                                    **({"selective":True} if selective_review and semantic_ready else {}))
                                event["semantic_stop_shadow"] = qualification
                                if native_isolation and semantic_assisted:
                                    from review_execution_policy import failure_status
                                    failed=failure_status(shadow)
                                    if failed is not None:
                                        # An incomplete/failed review is not a negative
                                        # causal assessment. Preserve the draft, no
                                        # acceptance, no evidence credit, no blind retry.
                                        event["review_execution_failure"]={
                                            "status":shadow["status"],"outcome":failed,
                                            "request_round":shadow.get("request_round"),
                                            "native_acceptance_authorized":False}
                                        event["review_phase"]="semantic_review_execution_failed"
                                        event["asrs_decision"]=dict(result,decision="abstain",
                                            next_action=None,terminal_status="review_execution_failed",
                                            reason=shadow["status"])
                                        return hold(state,step,event,failed,
                                            "ASRS structured review execution failed; evidence judgment unavailable.")
                                if semantic_assisted and qualification["decision"] == "eligible_for_experimental_review":
                                    event["native_gate_before_semantic"] = result
                                    result = dict(result, decision="accept",eligible=[proposed],next_action=None,
                                        reason="observable_semantic_assisted",terminal_status="resolved_observable_semantic",
                                        qualification=qualification["qualification"])
                                    event["asrs_decision"] = result
                                    if selective_review and qualification["required_next_action"]==selective.REUSE and fresh_for_semantic():
                                        return finish_selected(selective.REUSE)
                                    choice = transition(result,draft_fresh=(not event["strict_followups"] or semantic_ready))
                                elif semantic_assisted and native_isolation:
                                    from asrs_semantic_stop import code_redraft_offer
                                    used=getattr(self,"_semantic_redraft_packets",set())
                                    offer=code_redraft_offer(self.ledger,candidate,info,result,plan,shadow,
                                        used_packets=used)
                                    if offer is not None:
                                        repair=transition(result,draft_fresh=False,alternative=offer)
                                        if repair.action==Action.REPAIR:
                                            self._semantic_redraft_packets=used | {offer["packet_id"]}
                                            event["review_phase"]="deferred_semantic_candidate_revision"
                                            event["semantic_redraft"]=offer
                                            event["asrs_decision"]=dict(result,decision="continue",next_action=None,
                                                terminal_status="need_more_evidence",reason="semantic_alternative_requires_fresh_draft")
                                            self.pending={"reason":"A candidate-blind source/effect comparison favors a different code mechanism. Inspect the cited observations and revise the diagnosis only if justified. This is a model assessment, not causal proof or permission to submit without normal verification.",
                                                "semantic_alternative":offer}
                                            return dispatch_continuation(hold, self, state, step, event, "repair")
                                    from asrs_semantic_stop import cross_family_redraft_offer
                                    used=getattr(self,"_cross_family_redraft_versions",set())
                                    cross=cross_family_redraft_offer(self.ledger,candidate,info,result,plan,shadow,
                                        used_versions=used)
                                    if cross is not None:
                                        cross_version,offer=cross
                                        repair=transition(result,draft_fresh=False,alternative=offer)
                                        if repair.action==Action.REPAIR:
                                            self._cross_family_redraft_versions=used | {cross_version}
                                            event["review_phase"]="deferred_cross_family_revision"
                                            event["cross_family_redraft"]=offer
                                            event["asrs_decision"]=dict(result,decision="continue",next_action=None,
                                                terminal_status="need_more_evidence",reason="cross_family_disagreement_requires_fresh_draft")
                                            self.pending={"reason":"A bounded comparison indicates a competing fault family. Inspect the cited source and runtime observations; reconsider the mechanism and submit a fresh diagnosis only if justified. No replacement cause is established and normal verification remains required.",
                                                "cross_family_alternative":offer}
                                            return dispatch_continuation(hold, self, state, step, event, "repair")
                            break
                # A ready observation-conditioned alternative need not wait
                # for the diagnostic model to guess its label. This is ASRS
                # review of existing inputs, never CDEA acquisition or native
                # acceptance. Reserve one corrective attempt before dispatch.
                if (native_isolation and semantic_assisted and choice.action==Action.ABSTAIN
                        and state.stop_reason!="run_failure" and not event["strict_followups"]):
                    from asrs_competitive_revision import choose_ready_alternative,revision_offer
                    used=getattr(self,"_competitive_revision_attempts",set())
                    selected=choose_ready_alternative(self.ledger,evaluated,proposed,result,plan,
                        event.get("performance_semantic_shadow"),used=used)
                    if selected is not None:
                        key,rival,rival_info,rival_packet=selected
                        self._competitive_revision_attempts=used | {key}
                        from semantic_shadow import assess_shadow
                        rival_review=assess_shadow(state,self.ledger,rival,rival_info,
                            remaining_models=max(0,self.agent.remaining),review_tokens=self.settings.review_tokens,
                            owner=getattr(self.agent,"model",None),review=self._semantic_review_view,
                            **({"selective":True} if selective_review else {}), **({"bounded_code_review":True} if bounded_code_review else {}))
                        event["competitive_comparison"]={"candidate":rival.identity,
                            "packet_id":rival_packet["packet_id"],"assessment":rival_review,
                            "native_acceptance_authorized":False}
                        if (rival_review or {}).get("status") == "semantic_review_budget_exhausted":
                            return execution_limited(hold, state, step, event, "competitive_review")
                        from review_execution_policy import failure_status
                        failed = failure_status(rival_review)
                        if failed is not None:
                            event['review_execution_failure'] = {
                                'status': rival_review['status'], 'outcome': failed,
                                'request_round': rival_review.get('request_round'),
                                'native_acceptance_authorized': False}
                            event['review_phase'] = 'competitive_review_execution_failed'
                            event['asrs_decision'] = dict(result, decision='abstain', next_action=None,
                                terminal_status='review_execution_failed', reason=rival_review['status'])
                            return hold(state, step, event, failed,
                                'ASRS competitive review execution failed; evidence judgment unavailable.')
                        offer=revision_offer(self.ledger,selected,rival_review)
                        if offer is not None:
                            repair=transition(result,draft_fresh=False,alternative=offer)
                            if repair.action==Action.REPAIR:
                                event["competitive_revision"]=offer
                                event["review_phase"]="deferred_competitive_revision"
                                event["asrs_decision"]=dict(result,decision="continue",next_action=None,
                                    terminal_status="need_more_evidence",reason="competitive_comparison_requires_fresh_draft")
                                self.pending={"reason":"An independently grounded comparison of an alternative mechanism is available. Reconsider the held proposal using the cited observations; submit a fresh diagnosis only if justified. This is comparative model judgment, not independent causal proof. No replacement is accepted.",
                                    "competitive_alternative":offer}
                                return dispatch_continuation(hold, self, state, step, event, "repair")
                # All graded actions are selected by the same controller;
                # this adapter only executes the selected transition.
                if choice.action == Action.REPAIR:
                    self._graded_repair_versions = repaired | {version}
                    event["review_phase"] = "deferred_qualified_alternative"
                    event["qualified_redraft_snapshot"] = exact_snapshot(
                        self.ledger, state, [event["draft"], alternative])
                    event["asrs_decision"] = dict(result,decision="continue",next_action=None,
                        terminal_status="need_more_evidence",reason=choice.reason)
                    self.pending = {"reason":"Independent evidence qualifies a different candidate. Inspect its observation references and submit a fresh diagnosis if justified.",
                                    "qualified_candidate":alternative}
                    return dispatch_continuation(hold, self, state, step, event, "repair")
                if choice.action == Action.REDRAFT:
                    event["review_phase"] = "deferred_new_observations"
                    event["asrs_decision"] = dict(result,decision="continue",next_action=None,
                        terminal_status="need_more_evidence",reason=choice.reason)
                    self.pending = {"reason":"New observations require a fresh draft and review."}
                    return dispatch_continuation(hold, self, state, step, event, "redraft")
                if choice.action == Action.REVIEW:
                    event["review_phase"] = "qualified_stable_evidence"
                    # A qualified local certificate is not blanket permission to skip
                    # review, or to claim global exclusion. Restrict the pending check
                    # to consistency with the frozen packet, not tool planning.
                    if (selective_review and result.get("terminal_status") == "resolved_bounded_local"):
                        event["bounded_numbered_review"] = True
                    purpose = ("bounded_local_consistency" if event.get("bounded_numbered_review")
                               else "qualified_draft_consistency")
                    refs = comparison_refs(evaluated, result,
                        (event.get("semantic_stop_shadow") or {}).get("review_basis_refs", ()))
                    outcome = self.assess_numbered_review(
                        state, step, packet, event, result, purpose, refs, draft_snapshot)
                    if outcome is None:
                        return execution_limited(hold, state, step, event, "review")
                    if outcome == "already_assessed":
                        event["asrs_decision"] = dict(result, decision="abstain",
                            next_action=None, terminal_status="stalled",
                            reason="numbered_review_already_assessed")
                        return hold(state, step, event, "abstain", "This unchanged draft was already reviewed.")
                    review_state = stop_review_state(outcome)
                    choice = transition(result,draft_fresh=review_state!="changed",review_state=review_state)
                else:
                    event["review_phase"] = "skipped_independent_gate_stalled"
                if choice.action == Action.ACCEPT:
                    if choice.reason=="program_verified_no_review":
                        event["review_phase"]="program_verified_no_review"
                        event["review_waiver"]={"policy":event["experimental_stop_policy"],"scope":"strict_program_gate_only",
                            "candidate":proposed,"native_acceptance_authorized":True}
                    event.update(decision="accept",verification=result["qualification"],reason=result["reason"])
                    return step
                # A stalled independent gate does not mean the Agent has
                # exhausted every admissible investigation. Permit a fresh
                # model-directed investigation without selecting a CDEA read.
                # Never override a rejected/invalid review or a hard conflict.
                if (native_isolation and choice.action in {Action.ABSTAIN,Action.PROVISIONAL}
                        and not event["review_attempts"] and state.stop_reason!="run_failure"):
                    from native_stop_recovery import continuation,reachability,semantic_recovery_checks
                    # Semantic uncertainty is not a new causal finding. Offer
                    # only unused native inputs that the comparator actually
                    # consumes, with the ordinary admission and hold guards.
                    from asrs_obstacles import (classify,code_discrimination,comparison_content,
                        zero_read_reconsideration_key)
                    lead_row=next(((c,i) for c,i in evaluated if c.identity==proposed),None)
                    lead_review=event.get("performance_semantic_shadow")
                    used_discrimination=getattr(self,"_code_discrimination_used",set())
                    discrimination=(code_discrimination(self.ledger,*lead_row,lead_review,result,plan,
                        used=used_discrimination)
                        if lead_row is not None else None)
                    recovery_evaluated=[(c,dict(i,semantic_recovery_checks=semantic_recovery_checks(
                        self.ledger,c,i,lead_review)+(discrimination[2] if discrimination else [])))
                        if c.identity==proposed else (c,i) for c,i in evaluated]
                    report=reachability(recovery_evaluated,proposed,self.ledger,self.registry,result)
                    event["native_gap_reachability"]=report
                    event["diagnostic_obstacle"]=classify(*(lead_row or (None,{})),result,lead_review,report)
                    # Only research content two can dispatch a scoped gap read.
                    # Reuse the frozen CDEA selector with just the admitted
                    # comparator-input alternatives, no M/L/X credit. Never
                    # accept a draft after a new read without re-submission.
                    # Earlier successful strict reads make the draft stale,
                    # not the current, subsequently prepared comparison.
                    # A prior failed dispatch is still a recovery blocker.
                    if (discrimination and automatic_acquisition
                            and all(r.get("status")=="read" for r in event["strict_followups"])
                            and any(g["kind"]=="semantic_discrimination_context" and g["state"]=="reachable"
                                    for g in report["groups"])
                            and not any(g["state"]=="reachable" and g["kind"]!="semantic_discrimination_context"
                                        for g in report["groups"])):
                        key,before_packet,offers=discrimination
                        c,i=lead_row
                        input_info=dict(i,next_checks=offers,all_next_checks_required=False,
                                        next_check_obligations=[],read_goal_kind="semantic_input")
                        input_plan,input_action=snapshot_read_plan(
                            [(c,input_info)],proposed,self.ledger,self.registry,attempted,
                            None,self.settings.acquisition,
                            multi_candidate=True,include_semantic_sources=False)
                        event["semantic_discrimination_plan"]=input_plan
                        if input_action is not None:
                            self._code_discrimination_used=used_discrimination | {key}
                            read=execute_planned_read(self.ledger,self.tools,input_action,append=append_observation)
                            event["strict_followups"].append({"decision_before":result,**read,
                                "purpose":"semantic_discrimination_input_not_causal_credit"})
                            if read["status"] == "budget":
                                return execution_limited(hold, state, step, event, "semantic_read", "tools")
                            from asrs_code_defect import code_conditions
                            from code_semantic_review import prepare_packet as prepare_code
                            fresh,detail=code_conditions(self.ledger,{"root_cause":lead["root_cause"],
                                "fault_object":lead["fault_object"]},observable=True)
                            after_packet=prepare_code(self.ledger,fresh,detail)["packet"]
                            changed=(after_packet is not None and comparison_content(before_packet)!=comparison_content(after_packet))
                            event["semantic_discrimination_result"]={"material_packet_changed":changed,
                                "read_status":read["status"],"native_acceptance_authorized":False}
                            if read["status"]=="read" and changed:
                                event["review_phase"]="deferred_new_semantic_input"
                                event["asrs_decision"]=dict(result,decision="continue",next_action=None,
                                    terminal_status="need_more_evidence",reason="fresh_semantic_input_requires_new_draft")
                                event["stop_transitions"].append({"action":"continue",
                                    "reason":"fresh_semantic_input_requires_new_draft",
                                    "minimum_tools":0,"minimum_models":2})
                                self.pending={"reason":"New observations require a fresh draft and review. A previously unresolved source/effect comparison has new scoped input. Inspect the actual return; it does not establish the root cause."}
                                return dispatch_continuation(hold, self, state, step, event, "redraft")
                            # No changed usable comparison: preserve the held
                            # result, don't resample or reopen the same episode.
                            report=reachability(evaluated,proposed,self.ledger,self.registry,result)
                            event["post_discrimination_reachability"]=report
                            recovery_evaluated=evaluated
                            discrimination=None
                    from asrs_binding_obligation_epoch import binding_epoch
                    binding_key=binding_epoch(self.ledger,recovery_evaluated,proposed,self.registry,report)
                    binding_used=getattr(self,"_binding_obligation_epochs",set())
                    repeat_binding=binding_key is not None and binding_key in binding_used
                    zero_key=zero_read_reconsideration_key(self.ledger,recovery_evaluated,proposed,report)
                    zero_used=getattr(self,"_zero_read_reconsideration_used",set())
                    recovery=(None if repeat_binding or (zero_key is not None and zero_key in zero_used) else
                        continuation(recovery_evaluated,proposed,self.ledger,self.registry,result,
                        previous_version=getattr(self,"_native_recovery_version",None)))
                    if zero_key is not None and zero_key in zero_used:
                        event["material_recovery_suppressed"]="unchanged_ready_comparison_content"
                    if repeat_binding:
                        event["material_recovery_suppressed"]="unchanged_same_scope_identity_read_offer"
                    if recovery is not None:
                        if binding_key is not None:
                            self._binding_obligation_epochs=binding_used | {binding_key}
                        if zero_key is not None:
                            self._zero_read_reconsideration_used=zero_used | {zero_key}
                        self._native_recovery_version,self.pending=recovery
                        self.pending["diagnostic_obstacle"]=event["diagnostic_obstacle"]
                        if discrimination:
                            self._code_discrimination_used=used_discrimination | {discrimination[0]}
                            for obligation in self.pending["evidence_obligations"]:
                                if obligation["condition"]=="semantic_discrimination":
                                    obligation["goal"]="The source assessment indicates a concrete operation but the comparative effect connection is undetermined. Inspect a fresh scoped anomaly channel if available. Do not treat missing logs as refutation or repeat the unchanged comparison."
                        event["review_phase"]="deferred_model_directed_investigation"
                        event["native_continuation"]={**self.pending,"observed_receipts":len(self._native_recovery_version)}
                        event["asrs_decision"]=dict(result,decision="continue",next_action=None,
                            terminal_status="need_more_evidence",reason="fresh_model_directed_investigation")
                        event["stop_transitions"].append({"action":"continue","reason":"fresh_model_directed_investigation",
                                                          "minimum_tools":self.pending["reachability"]["minimum_tools"],"minimum_models":3})
                        return dispatch_continuation(hold, self, state, step, event, "continue")
                # Distinguish terminal observation limitation from mechanism
                # disagreement only after all admitted continuation paths have
                # been considered. This is a supplementary outcome, not
                # native acceptance or an independently established M/L/X.
                if (native_isolation and semantic_assisted and choice.action == Action.ABSTAIN
                        and not event["review_attempts"] and state.stop_reason!="run_failure"):
                    from asrs_source_only_stop import terminal_source_assessment
                    lead_row=next(((c,i) for c,i in evaluated if c.identity==proposed),None)
                    if lead_row is not None:
                        grade=terminal_source_assessment(self.ledger,*lead_row,result,plan,
                            event.get("performance_semantic_shadow"),
                            event.get("post_discrimination_reachability") or event.get("native_gap_reachability"),
                            strict_followups=event["strict_followups"])
                        if grade is not None:
                            event["terminal_evidence_assessment"]=grade
                            from asrs_incident_bounded_review import acceptance_input,acceptance_qualified,QUALIFICATION
                            from semantic_shadow import assess_incident
                            from review_execution_policy import failure_status
                            reach=event.get("post_discrimination_reachability") or event.get("native_gap_reachability")
                            import asrs_ranked_stop as ranked
                            args=dict(symptom=state.metadata.get("query"),strict_followups=event["strict_followups"])
                            if best_effort:
                                args["best_effort"]=True
                            bounded=acceptance_input(self.ledger,*lead_row,result,plan,
                                event.get("performance_semantic_shadow"),reach,**args)
                            incident_packet=bounded["packet"]
                            event["incident_review_input_status"]=bounded["status"]
                            if incident_packet is not None:
                                # The existing native Submit must be fresh after all tool reads.
                                if event["strict_followups"]:
                                    event["stop_transitions"].append({"action":"redraft",
                                        "reason":"fresh_incident_draft_required","minimum_tools":0,"minimum_models":1})
                                    event["review_phase"]="deferred_incident_redraft"
                                    event["asrs_decision"]=dict(result,decision="continue",next_action=None,
                                        terminal_status="need_more_evidence",reason="fresh_incident_draft_required")
                                    self.pending={"reason":"New incident association observations require a fresh diagnosis. Inspect the recorded observations and submit only if justified."}
                                    return dispatch_continuation(hold, self, state, step, event, "redraft")
                                if joint_review and not event["strict_followups"]:
                                    from joint_terminal_review import from_numbered,parse_final
                                    from semantic_shadow import assess_joint_terminal
                                    from copy import deepcopy
                                    draft_before=deepcopy(step.action_input)
                                    current_numbered=ReviewPacket.from_draft(self.ledger,step.action_input)
                                    joint=from_numbered(incident_packet,current_numbered,state.question)
                                    if joint is not None:
                                        event["stop_transitions"].append({"action":"joint_review",
                                            "reason":"incident_and_final_consistency","minimum_tools":0,"minimum_models":1})
                                        assessment=assess_joint_terminal(state,joint,
                                            remaining_models=max(0,self.agent.remaining),review_tokens=self.settings.review_tokens,
                                            owner=getattr(self.agent,"model",None),review=self._semantic_review_view)
                                        event["joint_terminal_review"]=assessment
                                        event["review_phase"]="joint_incident_final"
                                        if (assessment or {}).get("status") == "semantic_review_budget_exhausted":
                                            return execution_limited(hold, state, step, event, "joint_review")
                                        failed=failure_status(assessment)
                                        if failed is not None:
                                            event["review_execution_failure"]={"status":assessment["status"],"outcome":failed,
                                                "request_round":assessment.get("request_round"),"native_acceptance_authorized":False}
                                            event["asrs_decision"]=dict(result,decision="abstain",next_action=None,
                                                terminal_status="review_execution_failed",reason=assessment["status"])
                                            return hold(state,step,event,failed,"ASRS joint review execution failed.")
                                        current=acceptance_input(self.ledger,*lead_row,result,plan,
                                            event.get("performance_semantic_shadow"),reach,**args)["packet"]
                                        fresh=ReviewPacket.from_draft(self.ledger,step.action_input)
                                        unchanged=(current==incident_packet and step.action_input==draft_before
                                            and from_numbered(current,fresh,state.question)==joint)
                                        valid=(unchanged and isinstance(assessment,dict)
                                            and assessment.get("status")=="structurally_valid_joint_assessment"
                                            and assessment.get("packet_id")==joint["packet_id"])
                                        parsed=parse_final(fresh,assessment) if valid else None
                                        if parsed is not None:
                                            event["bounded_incident_review"]=assessment["incident"]
                                            event["native_gate_before_semantic"]=result
                                            result=dict(result,decision="accept",eligible=[proposed],next_action=None,
                                                reason="observable_incident_assisted",terminal_status="resolved_observable_incident",
                                                qualification=QUALIFICATION)
                                            event["asrs_decision"]=result
                                            event.update(verdict=parsed["verdict"],evidence=parsed["evidence"],
                                                reviewed_candidate=fresh.candidates[parsed["candidate_id"]])
                                            choice=transition(result,draft_fresh=True,review_state="matched")
                                            if choice.action==Action.ACCEPT:
                                                event.update(decision="accept",verification=result["qualification"],reason=result["reason"])
                                                return step
                                        reason=("joint_review_evidence_changed" if not unchanged else
                                            "joint_review_original_parser_invalid" if valid and assessment.get("both_checks_positive") else
                                            "joint_review_not_qualified")
                                        status="format_incomplete" if reason=="joint_review_original_parser_invalid" else "abstain"
                                        event["asrs_decision"]=dict(result,decision="abstain",next_action=None,
                                            terminal_status="stalled",reason=reason)
                                        return hold(state,step,event,status,"ASRS joint review: "+reason)
                                if not event["strict_followups"]:
                                    event["stop_transitions"].append({"action":"incident_review",
                                        "reason":"incident_association","minimum_tools":0,"minimum_models":1})
                                    assessment=assess_incident(state,incident_packet,
                                        remaining_models=max(0,self.agent.remaining),review_tokens=self.settings.review_tokens,
                                        owner=getattr(self.agent,"model",None),review=self._semantic_review_view,
                                        **({"adaptive_review":True} if adaptive_review else {}))
                                    event["bounded_incident_review"]=assessment
                                    if (assessment or {}).get("status") == "semantic_review_budget_exhausted":
                                        return execution_limited(hold, state, step, event, "incident_review")
                                    failed=failure_status(assessment)
                                    if failed is not None:
                                        event["review_execution_failure"]={"status":assessment["status"],
                                            "outcome":failed,"request_round":assessment.get("request_round"),
                                            "native_acceptance_authorized":False}
                                        event["review_phase"]="incident_review_execution_failed"
                                        event["asrs_decision"]=dict(result,decision="abstain",next_action=None,
                                            terminal_status="review_execution_failed",reason=assessment["status"])
                                        return hold(state,step,event,failed,"ASRS incident review execution failed.")
                                    current=acceptance_input(self.ledger,*lead_row,result,plan,
                                        event.get("performance_semantic_shadow"),reach,**args)["packet"]
                                    ranking=best_effort and incident_packet.get("schema")==ranked.SCHEMA
                                    if ranking and isinstance(assessment,dict):
                                        event["ranking_verdict"]=assessment.get("verdict")
                                    if current==incident_packet and (ranked.qualified(current,assessment)
                                            if ranking else acceptance_qualified(current,assessment)):
                                        # This is a separate observable qualification, NOT a promotion
                                        # of the native M/L/X conditions. Apply the ordinary final review.
                                        event["native_gate_before_semantic"]=result
                                        result=dict(result,decision="accept",eligible=[proposed],next_action=None,
                                            reason="ranked_incident_draft" if ranking else "observable_incident_assisted",
                                            terminal_status="best_supported_draft" if ranking else "resolved_observable_incident",
                                            qualification=ranked.QUALIFICATION if ranking else QUALIFICATION)
                                        event["asrs_decision"]=result
                                        choice=transition(result,draft_fresh=True)
                                        if choice.action==Action.REVIEW:
                                            event["review_phase"]="ranked_draft_review" if ranking else "qualified_incident_association"
                                            purpose = "ranked_draft_consistency" if ranking else "incident_draft_consistency"
                                            refs = comparison_refs(evaluated, result, incident_basis_refs(incident_packet))
                                            outcome = self.assess_numbered_review(
                                                state, step, packet, event, result, purpose, refs, draft_snapshot)
                                            if outcome is None:
                                                return execution_limited(hold, state, step, event, "review")
                                            if outcome == "already_assessed":
                                                event["asrs_decision"] = dict(result, decision="abstain",
                                                    next_action=None, terminal_status="stalled",
                                                    reason="numbered_review_already_assessed")
                                                return hold(state, step, event, "abstain",
                                                            "This unchanged draft was already reviewed.")
                                            review_state = stop_review_state(outcome)
                                            if ranking and outcome in {"agrees", "different_candidate", "disagrees", "unresolved"}:
                                                final_packet=acceptance_input(self.ledger,*lead_row,event["native_gate_before_semantic"],
                                                    plan,event.get("performance_semantic_shadow"),reach,**args)["packet"]
                                                if final_packet!=incident_packet:
                                                    review_state="changed"
                                                    event["numbered_review_boundary"]["outcome"]="stale"
                                                    for key in ("verdict","evidence","reviewed_candidate"):
                                                        event.pop(key,None)
                                            choice=transition(result,draft_fresh=review_state!="changed",review_state=review_state)
                                            if choice.action==Action.ACCEPT:
                                                event.update(decision="accept",verification=result["qualification"],reason=result["reason"])
                                                if ranking:
                                                    event["terminal_evidence_assessment"]=dict(grade,
                                                        official_outcome="ranked_submission",native_acceptance_authorized=False)
                                                    event["ranked_submission"]={"candidate":proposed,
                                                        "conditions":grade["conditions"],"confirmed":False,
                                                        "packet_id":incident_packet["packet_id"]}
                                                return step
                                        event["asrs_decision"]=dict(result,decision="abstain",next_action=None,
                                            terminal_status="stalled",reason=choice.reason)
                                        status=event.get("review_execution_failure",{}).get("outcome","abstain")
                                        return hold(state,step,event,status,"ASRS incident final review: "+choice.reason)
                            terminal_reason={"refuted":"ranked_review_refuted_draft",
                                             "undetermined":"ranked_review_inconclusive"}.get(
                                                 event.get("ranking_verdict"), grade["grade"])
                            event["review_phase"]="source_only_terminal"
                            event["asrs_decision"]=dict(result,decision="abstain",next_action=None,
                                terminal_status="stalled",reason=terminal_reason)
                            return hold(state,step,event,"abstain","Snapshot ASRS: "+terminal_reason)
                if choice.action == Action.PROVISIONAL:
                    if choice.reason == "unreviewed_provisional_not_native_accept":
                        event["review_phase"] = "skipped_provisional_not_native_accept"
                        # Keep separate from the previously reviewed
                        # supplementary prediction and official scorer.
                        event["unreviewed_provisional_prediction"] = lead
                    else:
                        event["provisional_prediction"] = lead
                    return hold(state,step,event,"abstain","Snapshot ASRS: "+choice.reason)
                if choice.action != Action.ABSTAIN:
                    raise ValueError("Unexecuted graded stop transition")
                event["asrs_decision"] = dict(result,decision="abstain",next_action=None,
                    terminal_status="stalled",reason=choice.reason)
                status = event.get("review_execution_failure",{}).get("outcome","abstain")
                return hold(state,step,event,status,"Snapshot ASRS: "+choice.reason)
            if result["decision"] == "accept":
                if event["strict_followups"]:
                    event["asrs_decision"] = dict(result, decision="continue", reason="fresh_review_required")
                    if graded_bounded:
                        event["asrs_decision"]["terminal_status"] = "need_more_evidence"
                    self.pending = {"reason": "New observations require a fresh draft and review."}
                    return dispatch_continuation(hold, self, state, step, event, "redraft")
                if review["verdict"] == "supported" and review["candidate_id"] == lead["id"]:
                    event.update(decision="accept", verification=(result["qualification"] if graded_bounded else "local_bml_ablation" if bml_ablation else "strict_snapshot"),
                                 reason=result["reason"])
                    return step
                event["asrs_decision"] = dict(result, decision="abstain", reason="review_guard")
            return hold(state, step, event, "abstain", "Snapshot ASRS: " + event["asrs_decision"]["reason"])

    return bind_recovery_hook(partial(StrictSnapshotASRS, **options))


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
                requested = dispatch_review(self, state, packet, event)
                if requested is None:
                    return execution_limited(hold, state, step, event, "review")
                review, _ = requested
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
                            self.ledger, receipts.quota, self.registry, actual, details,
                            select_check=select_check, validated_arguments=validated_arguments, action_key=action_key)
                        plan["mode"] = "strict_auto"
                        event["runtime_plan"] = plan
                        next_action = plan["selected_action"] if proposed == candidate.identity else None
                        signature = (json.dumps([next_action["tool"], next_action["arguments"]], sort_keys=True)
                                     if next_action else None)
                        if signature in self.strict_suggested:
                            next_action = None
                        result = decide([candidate], scope="incident", proposed=proposed, format_valid=True,
                                        next_action=next_action)
                        event["asrs_decision"] = result
                        if result["decision"] != "continue":
                            break
                        self.strict_suggested.add(signature)
                        read = execute_planned_read(self.ledger, self.tools, next_action, append=append_observation)
                        automatic_reads.append({"decision_before": result, "conditions_before": details, **read})
                        if read["status"] == "budget":
                            return execution_limited(hold, state, step, event, "read", "tools")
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
                    return dispatch_continuation(hold, self, state, step, event, "redraft")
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
                                ledger, receipts.quota, self.registry, finding, details,
                                select_check=select_check, validated_arguments=validated_arguments, action_key=action_key)
                        except Exception as exc:
                            details["runtime_plan_error"] = type(exc).__name__
                    self.events[-1].setdefault("asrs_shadow", []).append(details)
                return finding

            self.assess_current = assess_with_trace

    return partial(ShadowQuotaASRS, reuse=True)
