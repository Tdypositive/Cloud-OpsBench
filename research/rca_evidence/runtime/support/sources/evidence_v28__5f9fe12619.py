"""Normalize native results and bind alternative incident and attempt evidence."""

from datetime import datetime
import ipaddress
import re

from mechanism_evidence import CPU_QUOTA, app_messages, cpu_quantity, parsed_pod, registry_name, valid_port
from run_pilot import decode_log

HOST = r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?"
ENDPOINT = re.compile(rf"(?:\[[0-9a-f:.]+\]|{HOST}|\*|):(\d{{1,5}})$", re.I)
LISTEN = re.compile(r'\b(?:listening|starting to listen)\s+on\s+(?:(?:tcp|http|https)\s*:\s*)?'
                    r'(?:port\s*:?\s*)?["\']?([^\s"\',;]+)', re.I)
AGE = re.compile(r"(?:\d+[dhmsw])+|<unknown>")
AVAILABILITY_ALERTS = {"servicedown", "serviceunavailable", "serviceunreachable", "healthcheckfailed",
                       "externalhealthcheckfailed", "servicehealthcheckfailed"}


def listening_ports(raw):
    result = set()
    for msg in app_messages(decode_log(raw)):
        if re.search(r"\b(failed|unable|cannot|could not|error)\b.*\blisten", msg, re.I):
            continue
        found = LISTEN.search(msg)
        if not found:
            continue
        value = found[1].rstrip(".")
        endpoint = ENDPOINT.fullmatch(value)
        if endpoint:
            port = endpoint[1]
            if value.startswith("["):
                try:
                    ipaddress.IPv6Address(value[1:value.index("]")])
                except ValueError:
                    continue
        elif "on port" in found[0].lower():
            port = value.lstrip(":")
        else:
            continue
        if valid_port(port):
            result.add(int(port))
    return sorted(result)


def pod_observations(raw, namespace, pod, replica):
    result = parsed_pod(raw, namespace, pod, replica)
    if not result or result["container_count"] != 1:
        return result
    section = re.search(r"(?ms)^Containers:[ \t]*\r?\n(.*?)(?=^\S|\Z)", raw)
    failures = {}
    if section and re.search(r"(?m)^\s*Reason:\s+(ErrImagePull|ImagePullBackOff)\s*$", section[1]):
        images = set(re.findall(r"(?m)^[ \t]+Image:[ \t]+(\S+)", section[1]))
        for line in raw.splitlines():
            if not re.match(r"\s*Warning\s+", line):
                continue
            image = re.search(r'Failed to pull image "([^"]+)"', line, re.I)
            lookup = re.search(rf"\blookup\s+({HOST})(?:\s|:)", line, re.I)
            if not (image and lookup and image[1] in images and lookup[1].lower() == registry_name(image[1])):
                continue
            error = line[lookup.end():].casefold()
            if "temporary failure in name resolution" in error or "eai_again" in error:
                failures.setdefault(lookup[1].lower(), set()).add("temporary_resolution_failure")
            elif "no such host" in error or "nxdomain" in error:
                failures.setdefault(lookup[1].lower(), set()).add("name_not_found")
    result["dns_failure_kinds"] = {name: sorted(kinds) for name, kinds in failures.items()}
    result["dns_pull_hosts"] = sorted(set(result["dns_pull_hosts"]) | failures.keys())
    return result


def endpoint_rows(raw, namespace):
    value = decode_log(raw)
    if isinstance(value, dict):
        items = value.get("items") if value.get("kind") == "EndpointsList" else [value]
        if not isinstance(items, list):
            return {}
        result = {}
        for item in items:
            if not isinstance(item, dict) or item.get("kind") != "Endpoints":
                continue
            meta = item.get("metadata")
            if not isinstance(meta, dict) or meta.get("namespace") != namespace or not isinstance(meta.get("name"), str):
                continue
            subsets = item.get("subsets")
            if subsets == []:
                result[meta["name"]] = "<none>"
            elif isinstance(subsets, list) and all(isinstance(subset, dict) and subset.get("addresses") == []
                                                    for subset in subsets):
                result[meta["name"]] = "<none>"
            else:
                result[meta["name"]] = None
        return result
    lines = raw.splitlines()
    if not lines or lines[0].split()[:3] != ["NAME", "ENDPOINTS", "AGE"]:
        return {}
    result = {}
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 2 or not AGE.fullmatch(parts[-1]):
            continue
        addresses = " ".join(parts[1:-1])
        if addresses == "<none>" or (addresses and all(ENDPOINT.fullmatch(p) for p in addresses.split(","))):
            result[parts[0]] = addresses
        else:
            result[parts[0]] = None
    return result


def event_time(value):
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else None


def availability_alerts(raw, namespace, ref, public):
    data = decode_log(raw)
    if isinstance(data, dict):
        data = data.get("alerts", [data])
    result = {}
    if not isinstance(data, list):
        return result
    window = public.get("incident_observation") or {}
    when = event_time(window.get("observed_at")) if isinstance(window, dict) else None
    for item in data:
        if not isinstance(item, dict):
            continue
        labels = item.get("labels", item)
        status = item.get("state", item.get("status"))
        status = status.get("state") if isinstance(status, dict) else status
        if not isinstance(labels, dict) or status not in ("active", "firing"):
            continue
        start = item.get("startsAt", item.get("timestamp"))
        start_time = event_time(start)
        end_time = event_time(item.get("endsAt"))
        if start_time is None or (when and (start_time > when or (end_time and end_time < when))):
            continue
        service = labels.get("service", labels.get("service_name"))
        alert = labels.get("alertname", "")
        if (labels.get("namespace") != namespace or not isinstance(service, str)
                or not re.fullmatch(HOST, service, re.I) or not isinstance(alert, str)
                or re.sub(r"[^a-z]", "", alert.casefold()) not in AVAILABILITY_ALERTS):
            continue
        result[service] = {"destination_kind": "availability_alert", "resolved_service": service,
                           "service_namespace": namespace, "alert": alert, "timestamp": start,
                           "state": status, "tool_ref": ref}
    return result


def reported_failure(public, namespace, known):
    row = public.get("incident_observation")
    if not isinstance(row, dict) or row.get("namespace") != namespace or row.get("status") != "failed":
        return None
    target = row.get("service")
    if (not isinstance(target, str) or target not in known or not event_time(row.get("observed_at"))
            or row.get("kind") not in ("external_health_check", "reported_service_outage")
            or not isinstance(row.get("reference"), str) or not row["reference"].strip()):
        return None
    return {"destination_kind": "reported_failure", "resolved_service": target, "service_namespace": namespace,
            "report_kind": row["kind"], "timestamp": row["observed_at"], "report_ref": row["reference"],
            "state": "failed"}


def upstream_services(raw, target):
    lines = raw.splitlines()
    if not lines or lines[0].strip() not in {f"[Service]: {target}", f"[Service]: {target} (Entrypoint)"}:
        return []
    line = next((line for line in lines if line.startswith("[Upstream (Called By)]:")), "")
    callers = [value.strip() for value in line.partition("]:")[2].split(",")]
    return sorted({name for name in callers if re.fullmatch(HOST, name, re.I) and name != target})


def resolve_attempt(raw, public, namespace, replica, account):
    """Resolve only an explicitly scoped creation attempt using sourced event identity."""
    incident = public.get("incident_observation")
    if (not isinstance(incident, dict) or incident.get("namespace") != namespace
            or incident.get("replicaset") != replica or not replica):
        return None
    attempt = incident.get("attempt_id")
    uid = incident.get("replicaset_uid")
    observed_at = event_time(incident.get("observed_at"))
    scope = incident.get("scope")
    if not (isinstance(attempt, str) and attempt and isinstance(uid, str) and uid and observed_at
            and scope in ("creation_attempt", "current_blocker")):
        return None
    data = decode_log(raw)
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return None
    matched = []
    quota_proof = None
    for item in data["items"]:
        if not isinstance(item, dict):
            continue
        owner = item.get("regarding", item.get("involvedObject"))
        if not isinstance(owner, dict) or (owner.get("kind"), owner.get("namespace"), owner.get("name"), owner.get("uid")) \
                != ("ReplicaSet", namespace, replica, uid):
            continue
        meta = item.get("metadata") or {}
        tags = meta.get("annotations") or {} if isinstance(meta, dict) else {}
        if not isinstance(tags, dict) or tags.get("requestID") != attempt:
            continue
        stamp = event_time(item.get("eventTime"))
        if (not stamp or stamp > observed_at or item.get("count", item.get("deprecatedCount", 1)) != 1
                or item.get("series")
                or item.get("reason") != "FailedCreate"):
            return None
        message = item.get("note", item.get("message"))
        if not isinstance(message, str):
            return None
        quota = CPU_QUOTA.search(message)
        if quota:
            name, raw_request, raw_used, raw_hard = quota.groups()
            request, used, hard = map(cpu_quantity, (raw_request, raw_used, raw_hard))
            if None in (request, used, hard) or used + request <= hard:
                return None
            proof = {"quota": name, "request": raw_request, "used": raw_used, "hard": raw_hard}
            if quota_proof and quota_proof != proof:
                return None
            quota_proof = proof
            matched.append("quota")
        elif (account and f"{namespace}/{account}:" in message
              and f'serviceaccount "{account}" not found' in message):
            matched.append("account")
        else:
            return None
    if not matched or len(set(matched)) != 1:
        return None
    if scope == "current_blocker":
        check = incident.get("same_attempt_account_check")
        if (matched[0] != "quota" or not account or not isinstance(check, dict)
                or (check.get("namespace"), check.get("replicaset_uid"), check.get("attempt_id"), check.get("account"))
                != (namespace, uid, attempt, account) or check.get("present") is not True
                or event_time(check.get("observed_at")) != observed_at or not check.get("reference")):
            return None
    return {"candidate": matched[0], "scope": scope, "attempt_id": attempt,
            "replicaset_uid": uid, "observed_at": incident["observed_at"], "quota_event": quota_proof}
