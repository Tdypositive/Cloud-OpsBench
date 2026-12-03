"""Prototype join over normalized, independently sourced incident receipts."""

from dataclasses import dataclass

from incident_binding import instant
from predicates import QUOTA_DIMENSIONS, quota_events


@dataclass(frozen=True)
class Receipt:
    observation_id: str
    capture: str
    namespace: str
    timestamp: str


@dataclass(frozen=True)
class FailedRequest(Receipt):
    request_id: str
    application: str
    service_uid: str
    failure_reason: str


@dataclass(frozen=True)
class BackendState(Receipt):
    service_uid: str
    selected_deployment_uids: tuple[str, ...]
    active_replicaset_uid: str
    blocking_attempt_id: str
    desired_replicas: int
    ready_replicas: int
    usable_endpoints: int


@dataclass(frozen=True)
class AdmissionAttempt(Receipt):
    attempt_id: str
    deployment_uid: str
    replicaset_uid: str
    verdict: str
    message: str


def verify_quota_impact(mechanism, root_target, report, capture, requests, states, admissions):
    """Check one incident impact path. Inputs must come from trusted collectors."""
    if not report:
        return {"status": "report_context_unavailable"}
    namespace = report["namespace"]
    if root_target != f"namespace/{namespace}" or mechanism not in QUOTA_DIMENSIONS:
        return {"status": "unsupported_root_scope"}
    start, end = instant(report["window_start"]), instant(report["window_end"])
    if not start or not end or start > end:
        return {"status": "report_window_unverified"}

    def in_capture(receipt):
        return bool(receipt.observation_id and capture and receipt.capture == capture
                    and receipt.namespace == namespace)

    matched_requests = [(row, instant(row.timestamp)) for row in requests
                        if in_capture(row) and row.request_id == report["request_id"]
                        and row.application == report["target"]]
    matched_requests = [(row, when) for row, when in matched_requests if when and start <= when <= end]
    if len(matched_requests) != 1:
        return {"status": "reported_request_unverified_or_ambiguous"}
    request, when = matched_requests[0]
    if not request.service_uid or request.failure_reason != "downstream_no_eligible_backend":
        return {"status": "dependency_failure_unverified"}

    backends = [row for row in states if in_capture(row) and row.service_uid == request.service_uid
                and instant(row.timestamp) == when]
    if len(backends) != 1:
        return {"status": "event_time_backend_unverified_or_ambiguous"}
    backend = backends[0]
    if (len(backend.selected_deployment_uids) != 1 or not backend.selected_deployment_uids[0]
            or not backend.active_replicaset_uid or not backend.blocking_attempt_id
            or backend.desired_replicas <= 0 or backend.ready_replicas != 0 or backend.usable_endpoints != 0):
        return {"status": "backend_blockage_unverified"}

    attempts = [row for row in admissions if in_capture(row) and row.attempt_id == backend.blocking_attempt_id]
    if len(attempts) != 1:
        return {"status": "blocking_attempt_unverified_or_ambiguous"}
    attempt = attempts[0]
    attempt_time = instant(attempt.timestamp)
    if (not attempt_time or attempt_time > when or attempt.verdict != "pod_create_rejected"
            or attempt.deployment_uid != backend.selected_deployment_uids[0]
            or attempt.replicaset_uid != backend.active_replicaset_uid):
        return {"status": "attempt_binding_unverified"}
    exceeded = [row for row in quota_events(attempt.message) if row["exceeds"]]
    if not exceeded or any(row["dimension"] not in QUOTA_DIMENSIONS[mechanism] for row in exceeded):
        return {"status": "single_quota_mechanism_unverified"}

    return {"status": "verified_impact_path", "root_target": root_target, "mechanism": mechanism,
            "report_target": request.application, "request_id": request.request_id,
            "request_time": when.isoformat(), "attempt_id": attempt.attempt_id,
            "service_uid": backend.service_uid, "deployment_uid": attempt.deployment_uid,
            "replicaset_uid": attempt.replicaset_uid, "quota_arithmetic": exceeded,
            "observation_ids": [request.observation_id, backend.observation_id, attempt.observation_id]}
