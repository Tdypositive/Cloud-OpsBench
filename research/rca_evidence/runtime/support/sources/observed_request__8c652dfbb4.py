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


def observed_failed_calls(records, namespace):
    question = records.get("question")
    if not question:
        return []
    captured = [record for record in records.values() if record.snapshot_id == question.snapshot_id and record.status == "recorded"]
    sockets = service_sockets(captured, namespace)
    result = {}
    for record in captured:
        caller = record.arguments.get("service_name")
        if record.tool != "GetErrorLogs" or record.arguments.get("namespace") != namespace or not caller:
            continue
        payload = decode(record.text)
        patterns = payload.get("patterns") if isinstance(payload, dict) else None
        if not isinstance(patterns, list):
            continue
        for pattern in patterns:
            event = decode(pattern.get("sample")) if isinstance(pattern, dict) else None
            if not isinstance(event, dict) or event.get("severity") != "error":
                continue
            request, time, message = event.get("http.req.id"), event.get("timestamp"), event.get("error")
            if not isinstance(request, str) or not request or not instant(time) or not isinstance(message, str):
                continue
            found = {(address(ip), int(port)) for ip, port in DIAL_REFUSED.findall(message)}
            if len(found) != 1:
                continue
            ip, port = next(iter(found))
            targets = sockets.get((ip, port), {})
            if len(targets) != 1:
                continue
            service, refs = next(iter(targets.items()))
            key = caller, request, time, service, ip, port
            result[key] = {"namespace": namespace, "caller": caller, "request_id": request, "timestamp": time,
                           "path": event.get("http.req.path"), "service": service, "ip": ip, "port": port,
                           "symptom": "connection_refused", "log_observation": record.id,
                           "service_observations": sorted(refs), "endpoint_snapshot": endpoint_state(captured, namespace, service),
                           "matching_workload_template_observations": configuration_binding(captured, namespace, service),
                           "claim_scope": "observed_failed_request_in_captured_snapshot", "reported_incident_verified": False}
    return list(result.values())
