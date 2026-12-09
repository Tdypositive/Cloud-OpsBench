"""Bind independent audit receipts once and share the qualified fact across tools."""

from dataclasses import fields, replace
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1配额独立采集对照"))

import run_independent_quota as independent
from numbered_review import ReviewPacket
from shared_gap_loop import run_gap


quota, old_policy, r = independent.quota, independent.policy, independent.r
ADMISSION_FIELDS = {item.name for item in fields(quota.AdmissionAttempt)}
REQUEST_FIELDS = {item.name for item in fields(quota.FailedRequest)}


def admission_receipts(ledger, backend):
    """Index same-capture records by audit identity, preserving conflicts as conflicts."""
    observed = []
    for tool in (quota.ATTEMPT_TOOL, "ReadHistoricalDenial"):
        for record, raw in quota.only(ledger, tool):
            expected = {"name": backend.blocking_attempt_id, "namespace": backend.namespace} if tool == quota.ATTEMPT_TOOL else {}
            if (record.arguments != expected or raw.get("capture") != backend.capture or raw.get("namespace") != backend.namespace
                    or raw.get("attempt_id") != backend.blocking_attempt_id or raw.get("observation_id") != raw.get("attempt_id")
                    or not ADMISSION_FIELDS <= raw.keys() or not quota.instant(raw.get("timestamp"))):
                continue
            values = {name: raw[name] for name in ADMISSION_FIELDS}
            values["timestamp"] = quota.instant(values["timestamp"]).isoformat()
            observed.append((record.id, quota.AdmissionAttempt(**values)))
    return observed


def identity_assess(ledger):
    if success := independent.revised.exact_success(ledger):
        return success
    if not old_policy.anchored(ledger):
        return old_policy.assess(ledger)
    (report_record, report), = quota.only(ledger, "ReadReport")
    (backend_record, raw), = quota.only(ledger, "ReadObservedBackend")
    backend = quota.BackendState(**(raw | {"selected_deployment_uids": tuple(raw["selected_deployment_uids"])}))
    observations = [(row, record) for row, record in quota.only(ledger, quota.REQUEST_TOOL)
                    if row.arguments == {"request_id": report["request_id"], "namespace": backend.namespace}
                    and record.get("http_status") == 503 and REQUEST_FIELDS <= record.keys()
                    and record["request_id"] == report["request_id"] and record["service_uid"] == backend.service_uid
                    and record["application"] == report["target"] and record["capture"] == backend.capture
                    and record["namespace"] == backend.namespace and quota.instant(record["timestamp"]) == quota.instant(backend.timestamp)]
    if len(observations) != 1:
        return quota.Assessment("unresolved", frozenset(), {"missing": [quota.REQUEST]})
    request_row, raw_request = observations[0]
    request = quota.FailedRequest(**{name: raw_request[name] for name in REQUEST_FIELDS})
    admissions = admission_receipts(ledger, backend) if backend.blocking_attempt_id else []
    values = list(dict.fromkeys(attempt for _, attempt in admissions))
    refs = [ref for ref, _ in admissions]
    if len(values) > 1:
        return quota.Assessment("competing", frozenset({quota.REQUEST}),
                                {"status": "conflicting_versions_of_same_audit_id", "attempt_refs": refs})
    proof = quota.verify_quota_impact(quota.FAULT, f"namespace/{ledger.namespace}", report, backend.capture,
                                     [request], [backend], values)
    if proof["status"] != "verified_impact_path":
        return quota.Assessment("unresolved", frozenset({quota.REQUEST}), proof)
    return quota.Assessment("supported", frozenset({quota.REQUEST, quota.ATTEMPT}), proof | {
        "http_status": raw_request["http_status"], "request_ref": request_row.id, "report_ref": report_record.id,
        "backend_ref": backend_record.id, "attempt_ref": refs[0], "equivalent_attempt_refs": refs})


class ReceiptTools(r.BudgetedTools):
    def __init__(self, *args, reuse, **kwargs):
        super().__init__(*args, **kwargs)
        self.reuse_identity = reuse
        self.identity_reuses = []

    def execute(self, tool, args):
        if self.reuse_identity and tool == quota.ATTEMPT_TOOL and self.normalize(tool, args) == args:
            known = identity_assess(self.ledger)
            proof = known.proof
            if known.status == "supported" and args == {"name": proof["attempt_id"], "namespace": self.ledger.namespace}:
                phase = self.state.current_step + 1
                self.reused[phase] = proof["attempt_ref"]
                self.identity_reuses.append({"step": phase, "reference": proof["attempt_ref"], "attempt_id": proof["attempt_id"]})
                return {"observation": "The same independently verified admission receipt is already recorded.",
                        "error": None, "success": True, "latency": 0.0}
        return super().execute(tool, args)


class ReceiptASRS(independent.revised.DirectionalQuotaASRS):
    """Use the same proposal and review behavior with an optional receipt identity gate."""

    def __init__(self, *args, reuse, **kwargs):
        super().__init__(*args, **kwargs)
        self.assess_current = identity_assess if reuse else self.old_assess

    @staticmethod
    def old_assess(ledger):
        return independent.revised.exact_success(ledger) or old_policy.assess(ledger)

    def after_action(self, state, step):
        if step.action_type != "submit" or step.error or self.settings.goal != r.INCIDENT_GOAL:
            return super().after_action(state, step)
        payload = step.action_input
        codes = {quota.FAULT: "supported", old_policy.NO_ATTRIBUTION: "refuted"}
        namespace = f"namespace/{self.ledger.namespace}"
        originals = payload["top_3_predictions"]
        predictions = [candidate | {"fault_object": namespace}
                       if candidate["root_cause"] in codes and candidate["fault_object"] == self.ledger.namespace else candidate
                       for candidate in originals]
        if originals != predictions:
            payload = payload | {"top_3_predictions": predictions}
            step = replace(step, action_input=payload, final_answer=json.dumps(payload))
        packet = ReviewPacket.from_draft(self.ledger, payload)
        lead = packet.candidates[packet.lead]
        event = {"round": step.step_id, "lead_candidate": lead, "draft": payload, "scope": self.settings.goal,
                 "review_attempts": [], "normalized_fault_object": originals[0]["fault_object"] != lead["fault_object"]}
        self.events.append(event)
        if self.agent.remaining <= 0:
            return self.hold(state, step, event, "max_steps", "The shared model budget cannot fund review.")
        review, _ = self.request_review(state, packet, event)
        if review is None:
            status = "run_failure" if state.stop_reason == "run_failure" else "format_incomplete"
            return self.hold(state, step, event, status, "The numbered review could not be validated.")
        event.update(verdict=review["verdict"], evidence=review["evidence"], reviewed_candidate=packet.candidates[review["candidate_id"]])
        actual = self.assess_current(self.ledger)
        event["scope_finding"] = {"status": actual.status, "details": actual.proof}
        desired = codes.get(lead["root_cause"])
        if not desired or lead["fault_object"] != namespace:
            return self.hold(state, step, event, "abstain", "No bound incident claim is available.")
        if actual.status == desired and review["verdict"] == "supported" and review["candidate_id"] == lead["id"]:
            return self.submit_verified(step, event, actual)
        if actual.status in {"supported", "refuted"} and len(self.events) == 1 and self.agent.remaining >= 2:
            self.pending = {"reason": "Reconsider the disagreement using the independently verified request evidence.",
                            "proof": actual.proof}
            return self.hold(state, step, event, "continue", self.pending["reason"])
        if (actual.status == "unresolved" and not self.auto_used and old_policy.anchored(self.ledger)
                and self.tools.remaining > 0 and self.agent.remaining >= 2):
            report = self.follow_missing(state)
            event["gap_followup"] = report
            if report["status"] in {"supported", "refuted"}:
                self.pending = {"reason": "A newly verified observation warrants a fresh draft for this request.", "proof": report["proof"]}
                return self.hold(state, step, event, "continue", self.pending["reason"])
        return self.hold(state, step, event, "abstain", "The observed scope and structured review do not jointly qualify the claim.")

    def follow_missing(self, state):
        self.auto_used = True
        result = run_gap(self.ledger, state, self.registry, quota.QUESTION, quota.read_checks, self.assess_current,
                         enabled=True, budget=self.tools.remaining)
        for item in result["archive_reads"]:
            row = item["receipt"]
            self.tools.receipts.append({"tool": row["tool"], "arguments": row["args"],
                                       "observation_sha256": row["observation_sha256"], "error": row["error"]})
        return result
