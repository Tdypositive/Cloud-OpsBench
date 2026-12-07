"""Pure observation helpers extracted from the frozen research implementation.

Resource aliases/action keys: advisor.py and evidence_aware_advisor.py.
Cluster snapshot: mechanism_evidence.py, using run_pilot.py's decode_log.
Scheduling patterns: scoped_advisor.py.
Preserve frozen parsing semantics during structural migration.
"""
import ast
import json
import re


ALIASES = {
    "pod": "pods", "deploy": "deployments", "deployment": "deployments",
    "rs": "replicasets", "replicaset": "replicasets",
}


def resource_type(arguments):
    value = arguments.get("resource_type")
    return ALIASES.get(value, value) if isinstance(value, str) else None


def action_key(tool, arguments):
    # The native tools accept both singular and plural kind names.
    return tool, json.dumps(arguments | {"resource_type": resource_type(arguments)}, sort_keys=True)


def decode_log(raw):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        try:
            return ast.literal_eval(raw)
        except (ValueError, SyntaxError):
            return raw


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


SCHEDULING_EVENT = re.compile(
    r"^\s*Warning\s+FailedScheduling\s+.+?\b0/([1-9]\d*) nodes are available:\s*(.+)$",
    re.MULTILINE,
)
REASON_SEPARATOR = re.compile(r",\s*(?=[1-9]\d* node\(s\))")
