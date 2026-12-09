"""Verify the recorded pilot without making further cluster calls."""

import argparse
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit


HERE = Path(__file__).resolve().parent
packaged_lib = HERE / "verify_lib"
if packaged_lib.is_dir():
    sys.path.insert(0, str(packaged_lib))
else:
    sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "working_source/research/rca_evidence")]

from impact_chain import AdmissionAttempt, BackendState, FailedRequest, verify_quota_impact
from incident_binding import instant
from predicates import quota_events


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def endpoint_count(doc):
    return sum(len(subset.get("addresses", ())) for subset in doc.get("subsets", ()))


def matches_proxy_request(audit, uri, report):
    obj = audit.get("objectRef", {})
    if (audit.get("stage") != "ResponseComplete" or audit.get("verb") != "get"
            or obj.get("namespace") != report["namespace"] or obj.get("resource") != "services"
            or obj.get("subresource") != "proxy"):
        return False
    observed = urlsplit(audit.get("requestURI", ""))
    expected = urlsplit(uri)
    query = parse_qs(observed.query, keep_blank_values=True)
    # kubectl adds its request timeout to the URI sent to the API server.
    timeout = query.pop("timeout", None)
    return (observed.path == expected.path
            and query == parse_qs(expected.query, keep_blank_values=True)
            and query.get("rca_request") == [report["request_id"]]
            and (timeout is None or len(timeout) == 1 and bool(timeout[0])))


def run(folder):
    with (folder / "apiserver-audit.jsonl").open(encoding="utf-8") as handle:
        audit = [json.loads(line) for line in handle if line.strip()]
    receipts = {}
    for phase, status in (("blocked", 503), ("recovered", 200)):
        report = load(folder / f"{phase}-report.json")
        observation = load(folder / f"{phase}-observations.json")
        frontend = observation["frontend_observation"]
        require(frontend["received_request_id"] == report["request_id"],
                f"{phase}: frontend received a different request than the report")
        matching = [row for row in audit if matches_proxy_request(row, frontend["proxy_uri"], report)]
        require(len(matching) == 1, f"{phase}: missing or ambiguous proxy audit entry")
        event = matching[0]
        when = instant(event["requestReceivedTimestamp"])
        require(when and instant(report["window_start"]) <= when <= instant(report["window_end"]),
                f"{phase}: proxy request outside the independent report window")
        require(instant(observation["before_read_finished"]) <= when <= instant(event["stageTimestamp"])
                <= instant(observation["after_read_started"]),
                f"{phase}: endpoint reads did not bracket the proxy request")
        before, after = observation["before"], observation["after"]
        require(all(before["metadata"][key] == after["metadata"][key] for key in ("uid", "resourceVersion")),
                f"{phase}: object changed between bracketing reads")
        require(event["responseStatus"]["code"] == status == observation["frontend_http_status"],
                f"{phase}: frontend and proxy audit outcomes differ")
        endpoint_total = endpoint_count(before)
        require((endpoint_total == 0) == (phase == "blocked"), f"{phase}: unexpected ready endpoint count")
        require(phase != "blocked" or "no endpoints available for service" in frontend["proxy_stderr"].lower(),
                "Blocked proxy reported a different failure")
        service, deployment = observation["service"], observation["deployment"]
        require(service["spec"]["selector"] == deployment["spec"]["template"]["metadata"]["labels"],
                f"{phase}: service selector and workload labels differ")
        replicasets = [row for row in observation["replicasets"]["items"]
                       if row["spec"]["replicas"] > 0 and any(owner["uid"] == deployment["metadata"]["uid"]
                            for owner in row["metadata"]["ownerReferences"] if owner.get("controller"))]
        require(len(replicasets) == 1, f"{phase}: active ReplicaSet is ambiguous")
        receipts[phase] = (report, observation, event, service["metadata"]["uid"], deployment["metadata"]["uid"],
                           replicasets[0]["metadata"]["uid"], endpoint_total)

    report, observation, request_audit, service_uid, deployment_uid, replica_uid, count = receipts["blocked"]
    recovered_report, recovered_observation, recovered_audit, *recovered_scope = receipts["recovered"]
    require(recovered_scope[:3] == [service_uid, deployment_uid, replica_uid],
            "Service or workload identity changed between failure and recovery")
    require(observation["quota"]["spec"]["hard"]["pods"] == "0"
            and recovered_observation["quota"]["spec"]["hard"]["pods"] == "1"
            and observation["quota"]["metadata"]["uid"] == recovered_observation["quota"]["metadata"]["uid"],
            "The observed quota change is not the planned intervention")

    cutoff = instant(request_audit["requestReceivedTimestamp"])
    attempts = [row for row in audit if row.get("stage") == "ResponseComplete" and row.get("verb") == "create"
                and row.get("objectRef", {}).get("namespace") == report["namespace"]
                and row.get("objectRef", {}).get("resource") == "pods"
                and instant(row.get("stageTimestamp")) and instant(row["stageTimestamp"]) <= cutoff]
    require(not any(200 <= row["responseStatus"]["code"] < 300 for row in attempts),
            "Observed a Pod admitted before the blocked request")
    quota_attempts = []
    for row in attempts:
        owners = (row.get("requestObject") or {}).get("metadata", {}).get("ownerReferences", [])
        message = row["responseStatus"].get("message", "")
        if (row["responseStatus"]["code"] == 403
                and any(item.get("controller") and item.get("uid") == replica_uid for item in owners)
                and any(item["dimension"] == "pods" and item["quota"] == "pod-cap" and item["exceeds"]
                        for item in quota_events(message))):
            quota_attempts.append(row)
    require(quota_attempts, "No timed quota rejection with an explicit owner UID was recorded")
    rejection = max(quota_attempts, key=lambda row: instant(row["stageTimestamp"]))

    capture = folder.name
    namespace = report["namespace"]
    args = ("namespace_pod_quota_exceeded", f"namespace/{namespace}")
    failed = FailedRequest(request_audit["auditID"], capture, namespace, request_audit["requestReceivedTimestamp"],
                           report["request_id"], report["target"], service_uid, "downstream_no_eligible_backend")
    state = BackendState("blocked-observations.json", capture, namespace, failed.timestamp, service_uid,
                         (deployment_uid,), replica_uid, rejection["auditID"],
                         observation["deployment"]["spec"]["replicas"],
                         observation["deployment"].get("status", {}).get("readyReplicas", 0), count)
    admission = AdmissionAttempt(rejection["auditID"], capture, namespace, rejection["stageTimestamp"],
                                 rejection["auditID"], deployment_uid, replica_uid, "pod_create_rejected",
                                 rejection["responseStatus"]["message"])
    verified = verify_quota_impact(*args, report, capture, [failed], [state], [admission])
    require(verified["status"] == "verified_impact_path", f"Prototype refused the observed path: {verified}")
    recovered_request = FailedRequest(recovered_audit["auditID"], capture, namespace,
                                      recovered_audit["requestReceivedTimestamp"], recovered_report["request_id"],
                                      recovered_report["target"], service_uid, "successful_response")
    old_cause = verify_quota_impact(*args, recovered_report, capture, [recovered_request], [state], [admission])
    require(old_cause["status"] == "dependency_failure_unverified", "Old rejection was misattributed after recovery")
    output = {"blocked": {"http_status": 503, "ready_endpoints": 0, "path": verified},
              "recovered": {"http_status": 200, "ready_endpoints": recovered_scope[-1],
                            "old_cause_check": old_cause["status"], "proxy_audit_id": recovered_audit["auditID"]},
              "model_calls": 0}
    with (folder / "verified.json").open("x", encoding="utf-8") as handle:
        json.dump(output, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(json.dumps(output, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    run(parser.parse_args().folder.resolve())
