"""Independent evidence findings for the request-window Pod quota candidate.

X cannot be supported until competitor coverage is verified.
No model verdict or legacy assessment status is an input to these findings.
"""
from asrs_decision import Candidate, Finding
from asrs_competitors import quota_exclusion
from asrs_gaps import gaps
from asrs_receipts import scoped_requests, response_conflicts, audit_field_conflicts

POD_DIMENSIONS = {"pods", "count/pods"}


def evaluate(ledger, quota, admission_receipts):
    ns = ledger.namespace
    report_ref, report, requests = scoped_requests(ledger, quota)
    binding = mechanism = linkage = Finding()
    issues = []
    other_dimensions = set()
    dimension_refs = frozenset()
    conflicts = response_conflicts(requests) + audit_field_conflicts(requests, quota)
    admission_conflict_refs = []
    if conflicts:
        issues.append("conflicting_request_receipts")
    backends = quota.only(ledger, "ReadObservedBackend")
    backend = None
    attempts = []
    if report is not None and len(backends) == 1:
        br, raw = backends[0]
        fields = {"observation_id", "capture", "namespace", "timestamp", "service_uid",
                  "selected_deployment_uids", "active_replicaset_uid", "blocking_attempt_id",
                  "desired_replicas", "ready_replicas", "usable_endpoints"}
        deployments = raw.get("selected_deployment_uids")
        if (br.arguments == {} and fields <= raw.keys() and raw["namespace"] == ns
                and all(isinstance(raw[k], str) and raw[k] for k in
                        ("observation_id", "capture", "service_uid", "active_replicaset_uid"))
                and (not report.get("capture") or raw["capture"] == report["capture"])
                and isinstance(deployments, (list, tuple)) and len(deployments) == 1
                and isinstance(deployments[0], str) and deployments[0]
                and quota.instant(raw["timestamp"])):
            backend = quota.BackendState(**{k: tuple(deployments) if k == "selected_deployment_uids"
                                           else raw[k] for k in fields})
            if backend.blocking_attempt_id:
                observed = admission_receipts(ledger, backend)
                values = set(row for _, row in observed)
                if len(values) > 1:
                    issues.append("conflicting_admission_receipts")
                    admission_conflict_refs = sorted(ref for ref, _ in observed)
                elif len(values) == 1:
                    attempt = next(iter(values))
                    if (attempt.observation_id == attempt.attempt_id == backend.blocking_attempt_id
                            and attempt.capture == backend.capture and attempt.namespace == ns
                            and attempt.deployment_uid == deployments[0]
                            and attempt.replicaset_uid == backend.active_replicaset_uid):
                        attempts = [(ref, row) for ref, row in observed if row == attempt]
    if attempts:
        attempt = attempts[0][1]
        attempt_refs = frozenset(ref for ref, _ in attempts)
        attempt_time = quota.instant(attempt.timestamp)
        if (attempt.verdict == "pod_create_rejected" and isinstance(attempt.message, str)
                and attempt_time and attempt_time <= quota.instant(backend.timestamp)
                and quota.instant(backend.timestamp) <= quota.instant(report["window_end"])):
            exceeded = {row["dimension"] for row in quota.quota_events(attempt.message) if row["exceeds"]}
            other_dimensions = exceeded - POD_DIMENSIONS
            dimension_refs = frozenset({report_ref.id, br.id}) | attempt_refs
            if exceeded & POD_DIMENSIONS:
                mechanism = Finding(dimension_refs)
    # No arbitrary selection among multiple or conflicting current requests.
    if not conflicts and len(requests) == 1:
        rr, request = requests[0]
        refs = frozenset({report_ref.id, rr.id})
        if 200 <= request["http_status"] < 300 and request.get("failure_reason") == "successful_response":
            linkage = Finding(negative=refs)
        if (backend is not None and attempts and request.get("service_uid") == backend.service_uid
                and request["capture"] == backend.capture):
            refs = refs | {br.id} | attempt_refs
            binding = Finding(refs)
            when = quota.instant(request["timestamp"])
            attempt_time = quota.instant(attempt.timestamp)
            counts = (backend.desired_replicas, backend.ready_replicas, backend.usable_endpoints)
            if (request["http_status"] == 503 and request.get("failure_reason") == "downstream_no_eligible_backend"
                    and quota.instant(backend.timestamp) == when and attempt_time and attempt_time <= when
                    and attempt.verdict == "pod_create_rejected"
                    and all(type(n) is int for n in counts) and counts[0] > 0 and counts[1:] == (0, 0)):
                linkage = Finding(refs)
    # Preserve conflicting source references separately from proof polarity.
    request_conflict_refs = frozenset(
        ref for conflict in conflicts
        for row in conflict.get("responses", conflict.get("versions", []))
        for ref in row["refs"])
    admission_refs = frozenset(admission_conflict_refs)
    exclusion, rivals = quota_exclusion(binding, linkage, other_dimensions, dimension_refs)
    if request_conflict_refs or admission_refs:
        binding = Finding(binding.positive, binding.negative, request_conflict_refs | admission_refs)
    if admission_refs:
        mechanism = Finding(mechanism.positive, mechanism.negative, admission_refs)
    # A separately verified successful response refutes linkage regardless of
    # an inconsistent historical admission receipt.
    link_conflicts = request_conflict_refs | (admission_refs if not linkage.negative else frozenset())
    if link_conflicts:
        linkage = Finding(linkage.positive, linkage.negative, link_conflicts)
    candidate = Candidate(f"{quota.FAULT}@namespace/{ns}", "incident", binding, mechanism, linkage, exclusion)
    return candidate, {"issues": issues, "request_conflicts": conflicts,
                       "admission_conflict_refs": admission_conflict_refs,
                       "request_id": report.get("request_id") if report else None,
                       "capture": backend.capture if backend is not None else (report or {}).get("capture"),
                       "other_exceeded_dimensions": sorted(other_dimensions),
                       "exclusion_status": "competitor_universe_not_validated",
                       "competitors": {key: {"verdict": finding.verdict.value,
                                             "positive": sorted(finding.positive),
                                             "negative": sorted(finding.negative)}
                                       for key, finding in rivals.items()}}


def trace(ledger, quota, admission_receipts, *, evaluated=None):
    candidate, details = evaluated if evaluated is not None else evaluate(ledger, quota, admission_receipts)
    findings = (candidate.binding, candidate.mechanism, candidate.linkage, candidate.exclusion)
    result = {"candidate": candidate.identity, "scope": candidate.scope, **details,
            "conditions": {key: {"verdict": finding.verdict.value,
                                 "positive": sorted(finding.positive), "negative": sorted(finding.negative),
                                 "source_conflicts": sorted(finding.source_conflicts)}
                           for key, finding in zip("BMLX", findings)}}
    result["diagnostic_gaps"] = [{"slot": gap.slot, "kind": gap.kind} for gap in gaps(result)]
    return result
