"""Link an observed refused connection to a Service in the captured snapshot."""

from ipaddress import ip_address
import json
import re

import yaml

from incident_binding import instant
from predicates import resource_rows


DIAL_REFUSED = re.compile(r"\bdial tcp (\[[0-9a-fA-F:]+\]|\d+(?:\.\d+){3}):(\d+): connect: connection refused\b")


def decode(value):
    for _ in range(2):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except ValueError:
            return None
    return value


def upstream_callers(record, target, allowed):
    if record.status != "recorded":
        return []
    lines = record.text.splitlines()
    declared = [line for line in lines if line.startswith("[Service]:")]
    expected = f"[Service]: {target}"
    if len(declared) != 1 or (declared[0] != expected and not declared[0].startswith(expected + " (")):
        return []
    prefix = "[Upstream (Called By)]:"
    upstream = [line.removeprefix(prefix).strip() for line in lines if line.startswith(prefix)]
    if len(upstream) != 1 or not re.fullmatch(r"[\w.-]+(?:\s*,\s*[\w.-]+)*", upstream[0]):
        return []
    return sorted({name for name in re.split(r"\s*,\s*", upstream[0]) if name in allowed and name != target})


def exact_rows(record, kinds):
    if (record.tool != "GetResources" or record.arguments.get("resource_type") not in kinds
            or record.arguments.get("label_selector")):
        return []
    name = record.arguments.get("name")
    return [row for row in resource_rows(record.text) if not name or row["values"]["NAME"] == name]


def address(text):
    if not isinstance(text, str):
        return None
    try:
        return str(ip_address(text.strip("[]")))
    except ValueError:
        return None


def service_sockets(records, namespace):
    sockets = {}
    for row in records:
        if row.arguments.get("namespace") != namespace:
            continue
        for item in exact_rows(row, {"service", "services", "svc"}):
            values = item["values"]
            ip = address(values.get("CLUSTER-IP"))
            if not ip:
                continue
            for port in re.findall(r"\b(\d+)/TCP\b", values.get("PORT(S)", "")):
                destinations = sockets.setdefault((ip, int(port)), {})
                destinations.setdefault(values["NAME"], set()).add(row.id)
    return sockets


def endpoint_state(records, namespace, service):
    observations = {}
    for record in records:
        if record.arguments.get("namespace") != namespace:
            continue
        for item in exact_rows(record, {"endpoints", "endpoint", "ep"}):
            row = item["values"]
            if row["NAME"] == service and row.get("ENDPOINTS"):
                observations.setdefault(row["ENDPOINTS"], set()).add(record.id)
    if len(observations) != 1:
        return None
    value, refs = next(iter(observations.items()))
    return {"value": value, "empty": value == "<none>", "observation_ids": sorted(refs)}


def configuration_binding(records, namespace, service):
    matches = set()
    for record in records:
        if record.tool != "GetAppYAML" or record.arguments.get("app_name") != service:
            continue
        try:
            docs = list(yaml.safe_load_all(record.text))
        except yaml.YAMLError:
            continue
        for_service, for_deployment = [], []
        for doc in docs:
            if not isinstance(doc, dict) or not isinstance(doc.get("metadata"), dict):
                continue
            meta = doc["metadata"]
            if meta.get("namespace") != namespace or meta.get("name") != service or not isinstance(doc.get("spec"), dict):
                continue
            if doc.get("kind") == "Service":
                for_service.append(doc["spec"])
            if doc.get("kind") == "Deployment":
                for_deployment.append(doc["spec"])
        if len(for_service) != 1 or len(for_deployment) != 1:
            continue
        selector = for_service[0].get("selector")
        template = for_deployment[0].get("template")
        meta = template.get("metadata") if isinstance(template, dict) else None
        labels = meta.get("labels") if isinstance(meta, dict) else None
        if isinstance(selector, dict) and selector and isinstance(labels, dict) and all(
                isinstance(key, str) and isinstance(value, str) and labels.get(key) == value for key, value in selector.items()):
            matches.add(record.id)
    return sorted(matches)


def log_entries(record):
    payload = decode(record.text)
    if record.tool == "GetRecentLogs" and isinstance(payload, list):
        entries = payload
    elif record.tool == "GetErrorLogs" and isinstance(payload, dict) and isinstance(payload.get("patterns"), list):
        entries = [pattern.get("sample") for pattern in payload["patterns"] if isinstance(pattern, dict)]
    else:
        return []
    return [event for entry in entries if isinstance((event := decode(entry)), dict)]


def request_identity(event):
    identity = tuple(event.get(key) for key in ("http.req.id", "http.req.method", "http.req.path"))
    return identity if all(isinstance(value, str) and value for value in identity) else None


def http_outcome(logs, failure):
    identity = request_identity(failure)
    when = instant(failure.get("timestamp"))
    if not identity or not when:
        return None
    starts = set()
    completions = {}
    for record, events in logs:
        for event in events:
            if request_identity(event) != identity:
                continue
            time = instant(event.get("timestamp"))
            if not time:
                continue
            message = event.get("message")
            if message == "request started":
                starts.add(time)
            elif message == "request complete":
                status = event.get("http.resp.status")
                if type(status) is int and 100 <= status <= 599:
                    completions.setdefault((time, status), set()).add(record.id)
    if len(starts) != 1 or len(completions) != 1:
        return None
    start = next(iter(starts))
    (completed, status), refs = next(iter(completions.items()))
    if start <= when <= completed:
        return {"status": status, "completion_time": completed.isoformat(), "observation_ids": sorted(refs)}
    return None


def observed_failed_calls(records, namespace):
    question = records.get("question")
    if not question:
        return []
    captured = [record for record in records.values() if record.snapshot_id == question.snapshot_id and record.status == "recorded"]
    sockets = service_sockets(captured, namespace)
    logs = [(record, log_entries(record)) for record in captured if record.tool in ("GetErrorLogs", "GetRecentLogs")
            and record.arguments.get("namespace") == namespace and record.arguments.get("service_name")]
    recent_by_caller = {}
    for record, events in logs:
        if record.tool == "GetRecentLogs":
            recent_by_caller.setdefault(record.arguments["service_name"], []).append((record, events))
    result = {}
    for record, events in logs:
        caller = record.arguments["service_name"]
        for event in events:
            request, time, message = event.get("http.req.id"), event.get("timestamp"), event.get("error")
            when = instant(time)
            if not isinstance(request, str) or not request or not when or not isinstance(message, str):
                continue
            found = {(address(ip), int(port)) for ip, port in DIAL_REFUSED.findall(message)}
            if len(found) != 1:
                continue
            ip, port = next(iter(found))
            targets = sockets.get((ip, port), {})
            if len(targets) != 1:
                continue
            service, refs = next(iter(targets.items()))
            method, path = (event.get(key) if isinstance(event.get(key), str) else None
                            for key in ("http.req.method", "http.req.path"))
            key = caller, request, when, service, ip, port, method, path
            receipt = result.setdefault(key, {
                "namespace": namespace, "caller": caller, "request_id": request, "timestamp": time,
                "path": path, "method": method, "severity": event.get("severity"),
                "service": service, "ip": ip, "port": port, "symptom": "connection_refused",
                "log_observation": record.id, "log_observations": [], "service_observations": sorted(refs),
                "endpoint_snapshot": endpoint_state(captured, namespace, service),
                "matching_workload_template_observations": configuration_binding(captured, namespace, service),
                "claim_scope": "observed_failed_request_in_captured_snapshot", "failure_scope": "dependency_connection_refused",
                "reported_incident_verified": False, "caller_http_outcome": None})
            if record.id not in receipt["log_observations"]:
                receipt["log_observations"].append(record.id)
            outcome = http_outcome(recent_by_caller.get(caller, ()), event)
            if outcome:
                receipt["caller_http_outcome"] = outcome
    return list(result.values())
