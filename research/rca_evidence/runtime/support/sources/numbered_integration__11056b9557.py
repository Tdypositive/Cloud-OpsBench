"""Apply candidate-bound review using the shared tool and model budgets."""

from dataclasses import asdict

from claim_integration import ClaimHooks
from claim_review import select_check
from numbered_review import ReviewPacket
from run_v210 import DEFAULT_TOOL_LIMIT


class NumberedReviewHooks(ClaimHooks):
    def __init__(self, *args, review_model=None, scope_assessor=None):
        super().__init__(*args)
        self.review_model = self.agent.model if review_model is None else review_model
        self.scope_assessor = scope_assessor
        self.repair_used = False

    def after_action(self, state, step):
        if step.action_type != "submit" or step.error:
            return super().after_action(state, step)

        packet = ReviewPacket.from_draft(self.ledger, step.action_input)
        lead = packet.candidates[packet.lead]
        event = {"round": step.step_id, "draft": step.action_input, "scope": "captured_snapshot",
                 "lead_candidate": lead, "review_attempts": []}
        self.events.append(event)
        if self.agent.remaining <= 0:
            return self.hold(state, step, event, "max_steps", "No model calls remain for evidence review.")

        review, raw = self.request_review(state, packet, event)
        if state.stop_reason == "run_failure":
            return self.hold(state, step, event, "run_failure", "Evidence review request failed.")
        if review is None and not self.repair_used and self.agent.remaining > 0:
            self.repair_used = True
            repair = {"error": event["review_attempts"][-1]["error"], "response": raw[:3000],
                      "preserve": packet.repair_constraint(raw)}
            review, _ = self.request_review(state, packet, event, repair)
            if state.stop_reason == "run_failure":
                return self.hold(state, step, event, "run_failure", "Evidence review repair request failed.")
        if review is None:
            return self.hold(state, step, event, "format_incomplete", "Evidence review response could not be validated.")

        candidate = packet.candidates[review["candidate_id"]]
        verdict = review["verdict"]
        alternate = verdict == "supported" and candidate["id"] != lead["id"]
        event.update(verdict=verdict, reviewed_candidate=candidate, evidence=review["evidence"],
                     alternate_supported=alternate)
        scope = None
        if verdict == "supported" and not alternate:
            if self.scope_assessor is not None:
                scope = self.scope_assessor(self.ledger, lead)
                event["scope_finding"] = asdict(scope)
            if scope is None or scope.status in ("supported", "uncovered"):
                event.update(decision="accept", reason=review["reason"])
                return step

        checks = list(review["checks"])
        if scope and scope.details.get("suggested_tool") == "GetClusterConfiguration":
            checks.append({"tool": "GetClusterConfiguration", "arguments": {}, "basis": scope.refs[0],
                           "supports": "The claimed blocker excludes all matching nodes",
                           "challenges": "A matching node is excluded by another recorded constraint"})
        selected, candidates = select_check(checks, self.ledger, self.registry)
        event["valid_checks"] = candidates
        can_query = selected is not None and self.tools.calls < DEFAULT_TOOL_LIMIT and self.agent.remaining >= 3
        contested = scope is not None and scope.status == "competing"
        can_rerank = (alternate or verdict == "conflict" or contested) and self.agent.remaining >= 2
        if alternate:
            reason = "The evidence review supports a different candidate. Reconsider the ranking using the cited evidence."
        elif scope:
            reason = scope.reason
        else:
            reason = review["reason"] or "The evidence review did not support the leading candidate."
        if len(self.events) == 1 and (can_query or can_rerank):
            self.pending = {"reason": reason, "lead_candidate": lead, "reviewed_candidate": candidate,
                            "verdict": verdict, "evidence": review["evidence"],
                            "selected_check": selected if can_query else None}
            if scope:
                self.pending["scope_finding"] = event["scope_finding"]
            event["selected_check"] = self.pending["selected_check"]
            return self.hold(state, step, event, "continue", reason)
        return self.hold(state, step, event, "abstain", reason)

    def request_review(self, state, packet, event, repair=None):
        output = self.review_model.generate(packet.prompt(state.question, self.tool_description, repair))
        record = self.review_model.records[-1]
        raw = output.get("text") or ""
        if state.stop_reason == "run_failure":
            review, error = None, "request_failed"
        elif record.get("finish_reason") != "stop":
            review, error = None, "incomplete_model_output"
        else:
            review, error = packet.parse(raw, repair["preserve"] if repair else None)
        event["review_attempts"].append({"model_call": record["round"], "repair": repair is not None, "error": error})
        return review, raw
