"""Observe scoped mechanism evidence from native Kubernetes tool returns."""

from decimal import Decimal, InvalidOperation
import json
import re

import yaml

from audit_attribution import CPU_QUOTA
from run_pilot import decode_log, field, named

PROBE = "liveness_probe_incorrect_port"
AFFINITY = "node_affinity_mismatch"
IMAGE_DNS = "image_registry_dns_failure"
QUOTA = "namespace_cpu_quota_exceeded"
ACCOUNT = "missing_service_account"


def replica_counts(value):
    match = re.fullmatch(r"(\d+)\s+current\s*/\s*(\d+)\s+desired", value or "")
    return tuple(map(int, match.groups())) if match else None


def deployment_counts(value):
    match = re.search(r"(\d+) desired\s*\|\s*\d+ updated\s*\|\s*(\d+) total\s*\|\s*(\d+) available\b",
                      value or "")
    return tuple(map(int, match.groups())) if match else None


def cpu_quantity(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+(?:\.\d+)?m?", value):
        return None
    try:
        return Decimal(value[:-1]) / 1000 if value.endswith("m") else Decimal(value)
    except InvalidOperation:
        return None


def quota_evidence(rejected, current, deployment):
    historical = rejected.get("quota") or {}
    match = CPU_QUOTA.search(historical.get("message", ""))
    counts = replica_counts(rejected.get("replicas"))
    if not (match and current and counts and counts[0] == 0 < counts[1] and deployment.get("failed_create")):
        return None
    name, event_request, event_used, event_hard = match.groups()
    if not (name == historical.get("name") == current.get("name")):
        return None
    request, used, hard, old_request, old_used, old_hard = map(cpu_quantity, (
        rejected.get("request"), current.get("used"), current.get("hard"), event_request, event_used, event_hard,
    ))
    if None in (request, used, hard, old_request, old_used, old_hard):
        return None
    if request != old_request or used + request <= hard or old_used + old_request <= old_hard:
        return None
    return {"quota": name, "request": rejected["request"], "used": current["used"], "hard": current["hard"],
            "replicas": list(counts), "failed_attempt_observed": True}


def observed_conflict(rejected, account_event, other_rejections):
    return bool((account_event and rejected.get("account") and rejected.get("quota")) or other_rejections)


def valid_port(port):
    return port.isascii() and port.isdigit() and 1 <= int(port) <= 65535


def registry_name(image):
    name, separator, _ = image.partition("/")
    if not separator or ("." not in name and ":" not in name):
        return None
    host, colon, port = name.partition(":")
    pattern = r"[a-zA-Z0-9](?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?"
    return host.lower() if re.fullmatch(pattern, host) and (not colon or valid_port(port)) else None


def parsed_pod(raw, namespace, pod, replica):
    if not named(raw, namespace, pod) or field(raw, "Controlled By") != f"ReplicaSet/{replica}":
        return None
    phase = field(raw, "Status")
    standard = re.search(r"(?ms)^Containers:[ \t]*\r?\n(.*?)(?=^\S|\Z)", raw)
    container_section = standard[1] if standard else ""
    container_count = len(re.findall(r"(?m)^ {2}\S[^:\r\n]*:[ \t]*$", container_section))
    images = set(re.findall(r"(?m)^\s*Image:\s+(\S+)", container_section))
    hosts = {host for image in images if (host := registry_name(image))}
    ports = {int(p) for p in re.findall(r"(?m)^\s*Ports?:\s+(\d+)/TCP\b", container_section) if valid_port(p)}
    restarts = [int(r) for r in re.findall(r"(?m)^\s*Restart Count:\s+(\d+)", container_section)]
    probes = {int(p) for p in re.findall(r"(?m)^\s*Liveness:\s+[^\r\n]*?:(\d+)\b", container_section)
              if valid_port(p)}
    events = [line.strip() for line in raw.splitlines() if re.match(r"\s*Warning\s+", line)]
    probe_events = set()
    dns_failures = set()
    affinities = set()
    for line in events:
        if "Liveness probe failed:" in line and re.search(r"failed to connect|unable to connect|dial tcp", line, re.I):
            for port in re.findall(r":(\d+)(?![0-9])", line):
                if valid_port(port) and int(port) in probes:
                    probe_events.add(int(port))
        if "FailedScheduling" in line and phase == "Pending":
            affinity = re.search(r"0/(\d+)\s+nodes are available:.*?(\d+)\s+node\(s\) "
                                 r"didn't match Pod's node affinity/selector", line)
            if affinity and 0 < int(affinity[2]) <= int(affinity[1]):
                unschedulable = re.search(r"(\d+)\s+node\(s\) were unschedulable", line)
                affinities.add((int(affinity[1]), int(affinity[2]), int(unschedulable[1]) if unschedulable else 0))
        if "Failed to pull image" in line and "no such host" in line:
            lookup = re.search(r"\blookup\s+([a-zA-Z0-9.-]+)\s", line)
            image = re.search(r'Failed to pull image "([^"]+)"', line)
            if lookup and image and image[1] in images and lookup[1].lower() in hosts \
                    and lookup[1].lower() == registry_name(image[1]):
                dns_failures.add(lookup[1].lower())
    image_reason = re.search(r"(?m)^\s*Reason:\s+(ErrImagePull|ImagePullBackOff)\s*$", container_section)
    return {"pod": pod, "replica": replica, "namespace": namespace, "phase": phase,
            "container_count": container_count,
            "node_selectors_absent": field(raw, "Node-Selectors") == "<none>",
            "container_tcp_ports": sorted(ports), "restart_count": max(restarts, default=0),
            "liveness_probe_ports": sorted(probes), "failed_liveness_ports": sorted(probe_events),
            "affinity_rejections": [list(item) for item in sorted(affinities)],
            "dns_pull_hosts": sorted(dns_failures) if image_reason and container_count == 1 else []}


def app_messages(value):
    if isinstance(value, list):
        for item in value:
            yield from app_messages(item)
    elif isinstance(value, dict):
        if isinstance(value.get("message"), str) and value.get("timestamp"):
            yield value["message"]
    elif isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (ValueError, TypeError):
            return
        if decoded != value:
            yield from app_messages(decoded)


def listening_ports(raw):
    ports = set()
    for message in app_messages(decode_log(raw)):
        match = re.search(r"\blistening\s+on\s+port\s*:?\s*(\d{1,5})\b", message, re.I)
        if match and valid_port(match[1]):
            ports.add(int(match[1]))
    return sorted(ports)


def probe_evidence(pod, listeners, deployed):
    counts = deployment_counts(deployed)
    configured, failed = pod["liveness_probe_ports"], pod["failed_liveness_ports"]
    # Workload logs cannot bind a listener to an individual Pod in a multi-Pod snapshot.
    if not (counts and counts[0] == counts[1] == 1 and counts[2] == 0 and pod["container_count"] == 1
            and pod["restart_count"] > 0
            and len(configured) == len(failed) == len(listeners) == 1
            and configured == failed and listeners == pod["container_tcp_ports"] and configured != listeners):
        return None
    return {"probe_port": configured[0], "listener_port": listeners[0], "observed_restarts": pod["restart_count"]}


def deployment_affinity(raw, namespace, name):
    try:
        docs = list(yaml.safe_load_all(raw))
    except yaml.YAMLError:
        return None
    specs = []
    for doc in docs:
        if not isinstance(doc, dict) or doc.get("kind") != "Deployment":
            continue
        meta = doc.get("metadata") or {}
        if not isinstance(meta, dict):
            continue
        if meta.get("name") != name or meta.get("namespace") != namespace:
            continue
        spec = doc
        for key in ("spec", "template", "spec"):
            spec = spec.get(key) if isinstance(spec, dict) else None
        if not isinstance(spec, dict):
            return None
        # The scheduler groups affinity and nodeSelector failures. Do not guess between both.
        if spec.get("nodeSelector"):
            return None
        affinity = spec.get("affinity") or {}
        affinity = (affinity.get("nodeAffinity") or {}) if isinstance(affinity, dict) else {}
        required = (affinity.get("requiredDuringSchedulingIgnoredDuringExecution") or {}) if isinstance(affinity, dict) else {}
        if not isinstance(required, dict):
            return None
        specs.append(required.get("nodeSelectorTerms"))
    return specs[0] if len(specs) == 1 else None


def match_requirement(labels, rule):
    key = rule.get("key")
    op = rule.get("operator")
    values = rule.get("values", [])
    if not isinstance(key, str) or not key or not isinstance(values, list) or not all(
        isinstance(value, str) for value in values
    ):
        raise ValueError("Invalid required affinity field")
    if op == "In" and values:
        return key in labels and labels[key] in values
    if op == "NotIn" and values:
        return key not in labels or labels[key] not in values
    if op == "Exists" and not values:
        return key in labels
    if op == "DoesNotExist" and not values:
        return key not in labels
    if op in ("Gt", "Lt") and len(values) == 1:
        if key not in labels:
            return False
        try:
            n, threshold = int(labels[key]), int(values[0])
        except (TypeError, ValueError):
            return False
        return n > threshold if op == "Gt" else n < threshold
    raise ValueError("Unsupported required affinity operation")


def cluster_snapshot(raw):
    data = decode_log(raw)
    if not isinstance(data, dict):
        return None
    count, nodes = data.get("node_count"), data.get("nodes")
    if type(count) is not int or not isinstance(nodes, list) or count != len(nodes):
        return None
    if not all(isinstance(n, dict) and isinstance(n.get("name"), str) and isinstance(n.get("labels"), dict)
               and isinstance(n.get("taints"), list) for n in nodes):
        return None
    if len({n["name"] for n in nodes}) != count:
        return None
    return {"count": count, "nodes": nodes}


def affinity_evidence(pod, terms, cluster):
    if not (pod.get("node_selectors_absent") and isinstance(terms, list) and terms and cluster
            and len(pod["affinity_rejections"]) == 1):
        return None
    total, rejected_count, unschedulable_count = pod["affinity_rejections"][0]
    if total != cluster["count"] or total != rejected_count + unschedulable_count:
        return None
    available = []
    for node in cluster["nodes"]:
        taints = node["taints"]
        if "node.kubernetes.io/unschedulable:NoSchedule" in taints:
            continue
        if node.get("status") != "Ready" or taints:
            return None
        available.append(node)
    if len(available) != rejected_count:
        return None
    clauses = []
    for term in terms:
        if not isinstance(term, dict) or term.get("matchFields"):
            return None
        expressions = term.get("matchExpressions")
        if not isinstance(expressions, list) or not expressions or not all(isinstance(r, dict) for r in expressions):
            return None
        clauses.append(expressions)
    try:
        for node in available:
            # Evaluate every requirement so unsupported syntax cannot hide behind a failed clause.
            term_matches = [all([match_requirement(node["labels"], rule) for rule in clause]) for clause in clauses]
            if any(term_matches):
                return None
    except ValueError:
        return None
    return {"scheduler_total_nodes": total, "observed_rejected_count": rejected_count,
            "checked_schedulable_nodes": [node["name"] for node in available]}
