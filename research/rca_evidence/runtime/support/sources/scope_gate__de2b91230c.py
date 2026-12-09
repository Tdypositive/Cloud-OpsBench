"""Check attributable scope from observed facts before accepting model support."""

from dataclasses import dataclass, field as data_field
from datetime import datetime
from decimal import Decimal
import json
import re

from run_pilot import decode_log, field, label_map


CORDON = "node_cordon_mismatch"
TAINT = "taint_toleration_mismatch"
MEMORY = "memory_capacity_mismatch"
REQUEST = "code_missing_parameter"
UNSCHEDULABLE = "node.kubernetes.io/unschedulable"
PLACEMENT = {CORDON: "were unschedulable", TAINT: "untolerated taint", MEMORY: "insufficient memory"}


@dataclass(frozen=True)
class ScopeFinding:
    status: str
    scope: str
    reason: str
    refs: tuple = ()
    details: dict = data_field(default_factory=dict)


def displayed_values(raw, name):
    match = re.search(rf"(?m)^{re.escape(name)}:[ \t]*([^\r\n]*)\r?\n((?:[ \t]+[^\n]+\n)*)", raw)
    if match is None:
        return None
    values = [line.strip() for line in (match[1] + "\n" + match[2]).splitlines() if line.strip()]
    return [] if values == ["<none>"] else (values or None)


def parse_tolerations(raw):
    values = displayed_values(raw, "Tolerations")
    if values is None:
        return None
    result = []
    for line in values:
        match = re.fullmatch(r"([^=:\s]*)(?:=([^:\s]*))?(?::(NoExecute|NoSchedule|PreferNoSchedule))?"
                             r"(?: op=(Exists|Equal))?(?: for \d+s)?", line)
        if not match:
            return None
        key, value, effect, op = match.groups()
        if not key and op != "Exists":
            return None
        result.append((key, value or "", effect, op or "Equal"))
    return result


def parse_node_taints(taints):
    result = []
    for taint in taints:
        match = re.fullmatch(r"([^=:\s]+)(?:=([^:\s]*))?:(NoExecute|NoSchedule|PreferNoSchedule)", taint) if isinstance(taint, str) else None
        if not match:
            return None
        result.append((match[1], match[2] or "", match[3]))
    return result


def tolerated(taint, rules):
    key, value, effect = taint
    return any((not required_effect or effect == required_effect)
               and ((op == "Exists" and (not required_key or required_key == key))
                    or (op == "Equal" and required_key == key and required_value == value))
               for required_key, required_value, required_effect, op in rules)


def memory_bytes(value):
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([KMGTPE]i|[kMGTPE])?", value) if isinstance(value, str) else None
    if not match:
        return None
    amount, unit = match.groups()
    if not unit:
        return Decimal(amount)
    order = "KMGTPE".index(unit[0].upper()) + 1
    return Decimal(amount) * (1024 if unit.endswith("i") else 1000) ** order


def memory_request_lower_bound(raw):
    quantities = []
    for block in re.finditer(r"(?m)^([ \t]+)Requests:[ \t]*\r?\n((?:\1[ \t]+[^\r\n]+\r?\n)+)", raw):
        if match := re.search(r"(?m)^\s*memory:[ \t]*(\S+)\s*$", block[2]):
            if (parsed := memory_bytes(match[1])) is not None:
                quantities.append(parsed)
    # One container's explicit request is a sufficient lower bound for proving exclusion.
    return max(quantities, default=None)


def placement_witness(domain, blockers, claim):
    claimed = blockers[claim]
    independently_sufficient = [key for key, nodes in blockers.items() if key != claim and nodes == domain]
    covered = set().union(*blockers.values())
    if independently_sufficient or (claimed and claimed != domain and covered == domain):
        return "competing"
    return "supported" if claimed == domain else "unresolved"


def placement(ledger, app, mechanism):
    scope = "captured_placement_under_observed_requirements"
    pods = {pod["name"]: (ref, pod) for ref, pod in ledger.facts("pod")}
    active = [(ref, pod) for ref, pod in pods.values() if (pod["labels"] or {}).get("app") == app
              and pod["status"] == "Pending" and pod["scheduler_events"]]
    if len(active) != 1:
        return ScopeFinding("unresolved", scope, "The failure event is not bound to one observed Pending Pod for this app.")
    pod_ref, pod = active[0]
    cluster_ref, cluster = ledger.latest("cluster")
    if not cluster:
        return ScopeFinding("unresolved", scope, "The Pod event needs a matching node inventory.", (pod_ref,),
                            {"suggested_tool": "GetClusterConfiguration"})
    refs = (pod_ref, cluster_ref)
    events = pod["scheduler_events"]
    if any(event != events[-1] for event in events) or events[-1]["nodes"] != cluster["count"]:
        return ScopeFinding("unresolved", scope, "Scheduling events disagree or do not match this node inventory.", refs)
    raw = ledger.raw(pod_ref)
    fields, tolerations = displayed_values(raw, "Node-Selectors"), parse_tolerations(raw)
    selector = label_map(",".join(fields)) if fields else ({} if fields == [] else None)
    if selector is None or tolerations is None or any(node.get("status") != "Ready" for node in cluster["nodes"]):
        return ScopeFinding("unresolved", scope, "Pod requirements or node readiness cannot be verified.", refs)
    inventory = [node for node in cluster["nodes"] if all(node["labels"].get(key) == value for key, value in selector.items())]
    domain = {node["name"] for node in inventory}
    if not domain:
        return ScopeFinding("unresolved", scope, "There are no nodes matching the observed Pod selector.", refs)
    event_text = " ".join(events[-1]["restrictions"]).casefold()
    request = memory_request_lower_bound(raw)
    blockers = {key: set() for key in PLACEMENT}
    for node in inventory:
        taints = parse_node_taints(node["taints"])
        if taints is None:
            return ScopeFinding("unresolved", scope, "A node has an unrecognized taint form.", refs)
        for key, value, effect in taints:
            if effect not in {"NoSchedule", "NoExecute"} or tolerated((key, value, effect), tolerations):
                continue
            blocker = CORDON if key == UNSCHEDULABLE and effect == "NoSchedule" else TAINT
            if PLACEMENT[blocker] in event_text:
                blockers[blocker].add(node["name"])
        resources = node.get("allocatable_resources") or {}
        capacity = memory_bytes(resources.get("memory")) if isinstance(resources, dict) else None
        if request is not None and capacity is not None and request > capacity and PLACEMENT[MEMORY] in event_text:
            blockers[MEMORY].add(node["name"])
    status = placement_witness(domain, blockers, mechanism)
    reason = {"supported": "The claimed blocker excludes every node in the observed Pod placement scope.",
              "competing": "Other verified blockers account for placements that the claimed blocker does not resolve, or supply an independent sufficient explanation.",
              "unresolved": "The observed blocker does not establish coverage of this Pod's placement scope."}[status]
    return ScopeFinding(status, scope, reason, refs, {"pod": pod["name"], "nodes": sorted(domain),
                        "selector": selector, "blocked_nodes": {key: sorted(value) for key, value in blockers.items()}})


def request_records(ledger):
    seen = set()
    for entry in ledger.entries:
        if (entry["status"] != "observed" or entry["tool"] not in ("GetRecentLogs", "GetErrorLogs")
                or entry["args"].get("namespace") != ledger.namespace):
            continue
        raw = decode_log(ledger.raw(entry["step"]))
        rows = raw.get("events", []) if isinstance(raw, dict) else raw
        if not isinstance(rows, list):
            continue
        for row in rows:
            if (isinstance(row, dict) and row.get("kind") == "rpc_boundary" and row.get("namespace") == ledger.namespace
                    and row.get("service") == entry["args"].get("service_name")
                    and all(isinstance(row.get(key), str) and row[key] for key in ("service", "trace_id", "invocation_id", "call_id", "stage"))
                    and isinstance(row.get("fields"), dict)):
                try:
                    timestamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
                    signature = json.dumps(row, sort_keys=True)
                except (AttributeError, KeyError, TypeError, ValueError):
                    continue
                if timestamp.tzinfo is not None and signature not in seen:
                    seen.add(signature)
                    yield entry["step"], row | {"timestamp": timestamp}


def request_field_loss(ledger, app):
    scope = "same_request_field_transition"
    records = list(request_records(ledger))
    for send_ref, send in records:
        if send["service"] != app or send["stage"] != "send" or not send.get("peer"):
            continue
        source_call = (send["trace_id"], send["call_id"])
        source_invocation = (send["trace_id"], send["invocation_id"])
        alternate_sends = [row for _, row in records if row["stage"] == "send" and row["service"] == app
                           and (row["trace_id"], row["call_id"]) == source_call]
        inputs = [(ref, row) for ref, row in records if row["stage"] == "input" and row["service"] == app
                  and (row["trace_id"], row["invocation_id"]) == source_invocation]
        receives = [(ref, row) for ref, row in records if row["stage"] == "receive" and row["service"] == send["peer"]
                    and row.get("peer") == app and (row["trace_id"], row["call_id"]) == source_call]
        if len(alternate_sends) != 1 or len(inputs) != 1 or len(receives) != 1:
            continue
        input_ref, incoming = inputs[0]
        receive_ref, received = receives[0]
        required = received.get("missing_field")
        if (not isinstance(required, str) or not required or received.get("outcome") != "rejected_missing_field"
                or not incoming["timestamp"] <= send["timestamp"] <= received["timestamp"]
                or required not in send["fields"] or required not in received["fields"]
                or send["fields"][required] is not None or received["fields"][required] is not None
                or incoming["fields"].get(required) is None):
            continue
        return ScopeFinding("supported", scope, "The field was present at this service's input and null at its output in the same invocation.",
                            tuple(dict.fromkeys((input_ref, send_ref, receive_ref))), {"field": required, "call_id": send["call_id"]})
    return ScopeFinding("unresolved", scope, "A downstream missing field does not locate its origin without matched input, output and receive records.")


def assess_scope(ledger, candidate):
    mechanism, obj = candidate["root_cause"], candidate["fault_object"]
    if mechanism not in {*PLACEMENT, REQUEST}:
        return ScopeFinding("uncovered", "unverified", "No scope verifier is registered for this claim.")
    if not obj.startswith("app/") or not obj[4:]:
        return ScopeFinding("unresolved", "object_binding", "This mechanism requires an identified application.")
    if mechanism in PLACEMENT:
        return placement(ledger, obj[4:], mechanism)
    return request_field_loss(ledger, obj[4:])
