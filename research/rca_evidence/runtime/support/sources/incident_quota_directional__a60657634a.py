"""Use asymmetric evidence gates and allow a bound read to resolve reviewer disagreement."""

from dataclasses import replace

import incident_quota_online as previous
from numbered_review import ReviewPacket


quota, r = previous.quota, previous.r


def exact_success(ledger):
    """An independently linked successful current request refutes a claim about its failure."""
    contexts = quota.only(ledger, "ReadReport")
    if len(contexts) != 1:
        return None
    report_record, report = contexts[0]
    request_id, namespace = report["request_id"], ledger.namespace
    start, end = quota.instant(report["window_start"]), quota.instant(report["window_end"])
    if report["namespace"] != namespace or not start or not end or start > end:
        return None
    matching = []
    for record, value in quota.only(ledger, quota.REQUEST_TOOL):
        when = quota.instant(value.get("timestamp"))
        if (record.arguments == {"request_id": request_id, "namespace": namespace} and value.get("request_id") == request_id
                and value.get("namespace") == namespace and value.get("application") == report["target"]
                and value.get("observation_id") and when and start <= when <= end):
            matching.append((record, value))
    if len(matching) != 1:
        return None
    read, value = matching[0]
    code = value.get("http_status")
    if type(code) is int and 200 <= code < 300 and value.get("failure_reason") == "successful_response":
        return previous.Assessment("refuted", frozenset({quota.REQUEST}), {
            "current_request": request_id, "http_status": code, "request_ref": read.id, "report_ref": report_record.id,
            "request_time": value["timestamp"], "audit_id": value["observation_id"]})
    return None


class DirectionalQuotaASRS(previous.IncidentQuotaASRS):
    def request_review(self, state, packet, event, repair=None):
        # Preserve the numbered-review protocol and clarify the relation between an upstream cause and an intermediate failure.
        question = state.question + (
            " An upstream cause can explain a reported failure through an intermediate dependency failure. "
            "Require observed identity and time links for every edge. Distinguish the absence of such links from a proven contradiction. "
            "A matched successful current request contradicts a claim that this request failed.")
        return super().request_review(replace(state, question=question), packet, event, repair)

    def after_action(self, state, step):
        if step.action_type != "submit" or step.error or self.settings.goal != r.INCIDENT_GOAL:
            return super().after_action(state, step)
        packet = ReviewPacket.from_draft(self.ledger, step.action_input)
        lead = packet.candidates[packet.lead]
        event = {"round": step.step_id, "lead_candidate": lead, "draft": step.action_input, "scope": self.settings.goal,
                 "review_attempts": []}
        self.events.append(event)
        if self.agent.remaining <= 0:
            return self.hold(state, step, event, "max_steps", "The shared model budget cannot fund review.")
        review, _ = self.request_review(state, packet, event)
        if review is None:
            status = "run_failure" if state.stop_reason == "run_failure" else "format_incomplete"
            return self.hold(state, step, event, status, "The numbered review could not be validated.")
        event.update(verdict=review["verdict"], evidence=review["evidence"], reviewed_candidate=packet.candidates[review["candidate_id"]])
        actual = exact_success(self.ledger) or previous.assess(self.ledger)
        event["scope_finding"] = {"status": actual.status, "details": actual.proof}
        desired = {quota.FAULT: "supported", previous.NO_ATTRIBUTION: "refuted"}.get(lead["root_cause"])
        if not desired or lead["fault_object"] != f"namespace/{self.ledger.namespace}":
            return self.hold(state, step, event, "abstain", "No bound incident claim is available.")
        if actual.status == desired and review["verdict"] == "supported" and review["candidate_id"] == lead["id"]:
            return self.submit_verified(step, event, actual)
        if actual.status in ("supported", "refuted") and len(self.events) == 1 and self.agent.remaining >= 2:
            self.pending = {"reason": "Reconsider the disagreement using the independently verified request evidence.",
                            "proof": actual.proof, "leading_claim_matches_verified_proof": actual.status == desired}
            return self.hold(state, step, event, "continue", self.pending["reason"])
        if (actual.status == "unresolved" and not self.auto_used and previous.anchored(self.ledger)
                and self.tools.remaining > 0 and self.agent.remaining >= 2):
            report = self.follow_missing(state)
            event["gap_followup"] = report
            if report["status"] in ("supported", "refuted"):
                self.pending = {"reason": "New audited evidence warrants a fresh assessment; preserve the exact request scope.",
                                "proof": report["proof"], "leading_claim_matches_new_proof": report["status"] == desired}
                return self.hold(state, step, event, "continue", self.pending["reason"])
        return self.hold(state, step, event, "abstain", "The observed scope and structured review do not jointly qualify the claim.")
