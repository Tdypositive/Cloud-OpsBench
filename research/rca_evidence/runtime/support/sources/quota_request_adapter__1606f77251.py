"""Project independent audit and event-time backend observations into reusable gap checks."""

from dataclasses import asdict
import json
from pathlib import Path
import sys

from pydantic import BaseModel

from shared_gap_loop import Assessment, Branch, Check, Question, append_observation, scheduler


HERE = Path(__file__).resolve().parent
IMPACT = HERE.parents[1] / "GitHub研究分支预实验/跨对象归因预实验"
LIVE = IMPACT / "真实集群采集"
CAPTURE = LIVE / "runs/github-47157578406"
sys.path[:0] = [str(IMPACT), str(LIVE)]

from impact_chain import AdmissionAttempt, BackendState, FailedRequest, verify_quota_impact
from predicates import quota_events
from tools.cloudops import SimpleTool
from verify_live_pilot import endpoint_count, instant, load, matches_proxy_request, require


FAULT = "namespace_pod_quota_exceeded"
REQUEST = "reported_request"
ATTEMPT = "blocking_admission_attempt"
REQUEST_TOOL = "GetRequestAudit"
ATTEMPT_TOOL = "GetAdmissionAudit"
QUESTION = Question("Did this quota restriction cause the reported request to fail?", (
    Branch("supports", frozenset({REQUEST, ATTEMPT}), "The same failing request is linked to the scoped creation rejection."),
    Branch("challenges", frozenset({REQUEST}), "The same request completed successfully, ruling out this reported failure."),
))


class RequestQuery(BaseModel):
    request_id: str
    namespace: str


class AttemptQuery(BaseModel):
    name: str
    namespace: str


def inputs(phase):
    report = load(CAPTURE / f"{phase}-report.json")
    readout = load(CAPTURE / f"{phase}-observations.json")
    audit_path = CAPTURE / "apiserver-audit.jsonl"
    with audit_path.open(encoding="utf-8") as handle:
        audit = [json.loads(row) for row in handle if row.strip()]
    report_time = instant(report["window_start"]), instant(report["window_end"])
    frontend = readout["frontend_observation"]
    require(frontend["received_request_id"] == report["request_id"], "Frontend request identity differs from the report")
    event, = [row for row in audit if matches_proxy_request(row, frontend["proxy_uri"], report)]
    when, until = instant(event["requestReceivedTimestamp"]), instant(event["stageTimestamp"])
    require(report_time[0] <= when <= until <= report_time[1]
            and instant(readout["before_read_finished"]) <= when <= until <= instant(readout["after_read_started"]),
            "Endpoint state does not bracket the reported request")
    before, after = readout["before"], readout["after"]
    require(all(before["metadata"][key] == after["metadata"][key] for key in ("uid", "resourceVersion")),
            "Endpoint state changed during the recorded request")
    deployment, service = readout["deployment"], readout["service"]
    require(service["metadata"]["namespace"] == deployment["metadata"]["namespace"] == report["namespace"]
            and service["spec"]["selector"] == deployment["spec"]["template"]["metadata"]["labels"],
            "Service selector is not bound to the recorded workload")
    dep = deployment["metadata"]["uid"]
    replica, = [row for row in readout["replicasets"]["items"] if row["spec"]["replicas"] > 0 and
                any(owner["uid"] == dep and owner.get("controller") for owner in row["metadata"]["ownerReferences"])]
    rs, svc = replica["metadata"]["uid"], service["metadata"]["uid"]
    endpoint_total = endpoint_count(before)
    status = event["responseStatus"]["code"]
    require(status == readout["frontend_http_status"], "Frontend and audit outcomes differ")
    reason = "successful_response" if 200 <= status < 300 else "other_failure"
    if status == 503 and "no endpoints available for service" in frontend["proxy_stderr"].lower():
        reason = "downstream_no_eligible_backend"
    request = FailedRequest(event["auditID"], CAPTURE.name, report["namespace"], event["requestReceivedTimestamp"],
                            report["request_id"], report["target"], svc, reason)

    born = []
    for row in audit:
        obj = row.get("objectRef", {})
        owners = (row.get("requestObject") or {}).get("metadata", {}).get("ownerReferences", [])
        if (row.get("stage") == "ResponseComplete" and row.get("verb") == "create" and obj.get("resource") == "pods"
                and obj.get("namespace") == report["namespace"] and instant(row.get("stageTimestamp"))
                and instant(row["stageTimestamp"]) <= when and any(o.get("controller") and o.get("uid") == rs for o in owners)):
            born.append(row)
    quota_name = readout["quota"]["metadata"]["name"]
    denied = [row for row in born if row["responseStatus"]["code"] == 403 and any(
        fact["quota"] == quota_name and fact["dimension"] == "pods" and fact["exceeds"]
        for fact in quota_events(row["responseStatus"].get("message", "")))]
    require(denied, "Expected genuine historical denial in both phases")
    old = max(denied, key=lambda row: instant(row["stageTimestamp"]))
    admission = AdmissionAttempt(old["auditID"], CAPTURE.name, report["namespace"], old["stageTimestamp"], old["auditID"],
                                 dep, rs, "pod_create_rejected", old["responseStatus"]["message"])
    competing_admission = any(200 <= row["responseStatus"]["code"] < 300 for row in born)
    candidate = admission.attempt_id if not competing_admission and endpoint_total == 0 else ""
    backend = BackendState(f"{phase}-observations.json", CAPTURE.name, report["namespace"], request.timestamp, svc, (dep,), rs,
                           candidate, deployment["spec"]["replicas"], deployment.get("status", {}).get("readyReplicas", 0), endpoint_total)
    return {"report": report, "request": asdict(request) | {"http_status": status},
            "backend": asdict(backend), "admission": asdict(admission), "competing_admission": competing_admission}


def registry(data):
    report, admission = data["report"], data["admission"]

    def request(request_id, namespace):
        if (request_id, namespace) == (report["request_id"], report["namespace"]):
            return json.dumps(data["request"])
        return json.dumps({"reason": "No matching request in this registered source"})

    def attempt(name, namespace):
        if (name, namespace) == (admission["attempt_id"], admission["namespace"]):
            return json.dumps(admission)
        return json.dumps({"reason": "No matching admission attempt"})

    entries = (SimpleTool(REQUEST_TOOL, "Read the audit response for an exact independently reported request.", request, RequestQuery),
               SimpleTool(ATTEMPT_TOOL, "Read the admission audit for the identified Pod creation attempt.", attempt, AttemptQuery))
    return {tool.name: tool for tool in entries}


def prefix(data, *, historic=False):
    namespace = data["report"]["namespace"]
    ledger = scheduler.core.EvidenceLedger(namespace)
    append_observation(ledger, "ReadReport", {}, json.dumps(data["report"]))
    append_observation(ledger, "ReadObservedBackend", {}, json.dumps(data["backend"]))
    if historic:
        append_observation(ledger, "ReadHistoricalDenial", {}, json.dumps(data["admission"]))
    return ledger


def only(ledger, tool):
    return scheduler.route.objects(ledger, tool)


def read_checks(ledger, _finding):
    (report_ref, report), = only(ledger, "ReadReport")
    (backend_ref, backend), = only(ledger, "ReadObservedBackend")
    ns = ledger.namespace
    result = [Check("request_audit", REQUEST_TOOL, {"request_id": report["request_id"], "namespace": ns},
                    report_ref.id, frozenset({REQUEST}), "An exact in-window request received a matching downstream failure.",
                    "The exact request succeeded or the downstream failure could not be established.")]
    if key := backend["blocking_attempt_id"]:
        result.append(Check("bound_admission", ATTEMPT_TOOL, {"name": key, "namespace": ns}, backend_ref.id,
                            frozenset({ATTEMPT}), "The bound admission result records a scoped quota rejection.",
                            "The attempt is absent, out of scope, or rejected for a different reason."))
    return result


def assess(ledger):
    (_, report), = only(ledger, "ReadReport")
    (_, backend_raw), = only(ledger, "ReadObservedBackend")
    backend = BackendState(**(backend_raw | {"selected_deployment_uids": tuple(backend_raw["selected_deployment_uids"])}))
    requests = [(receipt, value) for receipt, value in only(ledger, REQUEST_TOOL) if
                receipt.arguments == {"request_id": report["request_id"], "namespace": ledger.namespace}
                and value.get("request_id") == report["request_id"] and value.get("service_uid") == backend.service_uid
                and value.get("capture") == backend.capture and value.get("namespace") == ledger.namespace
                and value.get("application") == report["target"] and instant(value.get("timestamp")) == instant(backend.timestamp)]
    if len(requests) != 1:
        return Assessment("unresolved", frozenset(), {"missing": [REQUEST]})
    req_ref, observed = requests[0]
    req = FailedRequest(**{key: value for key, value in observed.items() if key != "http_status"})
    if observed["http_status"] in range(200, 300) and req.failure_reason == "successful_response":
        return Assessment("refuted", frozenset({REQUEST}), {"current_request": req.request_id, "http_status": observed["http_status"],
                          "request_ref": req_ref.id, "ready_endpoints": backend.usable_endpoints})
    attempts = [(receipt, AdmissionAttempt(**value)) for receipt, value in only(ledger, ATTEMPT_TOOL)
                if backend.blocking_attempt_id and value.get("attempt_id") == backend.blocking_attempt_id
                and receipt.arguments == {"name": backend.blocking_attempt_id, "namespace": ledger.namespace}]
    proof = verify_quota_impact(FAULT, f"namespace/{ledger.namespace}", report, backend.capture, [req], [backend],
                                [value for _, value in attempts])
    if proof["status"] == "verified_impact_path":
        return Assessment("supported", frozenset({REQUEST, ATTEMPT}), proof | {"http_status": observed["http_status"],
                          "request_ref": req_ref.id, "attempt_ref": attempts[0][0].id})
    return Assessment("unresolved", frozenset({REQUEST}), proof)
