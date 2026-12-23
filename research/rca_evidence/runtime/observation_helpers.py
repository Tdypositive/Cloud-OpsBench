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
    # Native GetResources (both schemas) and DescribeResource case-fold
    # precisely these Pod aliases. Keep the wire spelling in the receipt;
    # do not trim whitespace, map unknown kinds or alter the object name.
    if isinstance(value, str) and value.lower() in {"po", "pod", "pods"}:
        return "pods"
    return ALIASES.get(value, value) if isinstance(value, str) else None


def service_arguments(arguments):
    """Service-only semantic view; native argument spellings and receipts remain untouched."""
    value = arguments.get("resource_type")
    if isinstance(value, str) and value.lower() in {"svc", "service", "services"}:
        return arguments | {"resource_type": "services"}
    return arguments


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


# Extracted from cloudopsbench_path_audit/audit_cold_start.py.
def field(text, key):
    prefix = key + ":"
    return next(
        (line.strip()[len(prefix):].strip() for line in text.splitlines()
         if line.strip().startswith(prefix)),
        "",
    )


def rows(text, prefix):
    lines = text.splitlines()
    if not lines or not lines[0].split()[:len(prefix)] == prefix:
        return {}
    return {parts[0]: parts for line in lines[1:] if (parts := line.split())}


def label_map(text):
    matches = text.split(",")
    if not text or any("=" not in value for value in matches):
        return None
    return dict(part.split("=", 1) for part in matches)


# Extracted from run_pilot.py.
def named(raw, namespace, name):
    return field(raw, "Name") == name and field(raw, "Namespace") == namespace


# Extracted from cloudopsbench_path_audit/evidence_semantics.py.
SNAPSHOT_UNKNOWN = re.compile(
    r"^(?:no (?:matching|resources\b|[\w-]+ found\b|(?:recent|error) logs found\b)|"
    r"connection failed\b|error from server \(notfound\))",
    re.IGNORECASE,
)
TOOL_ERROR = re.compile(r"^(?:error\b|an unexpected error\b|traceback\b)", re.IGNORECASE)


def response_status(raw):
    """A return without proven completeness cannot establish absence."""
    if raw is None or raw == [] or raw == {}:
        return "unknown"
    if isinstance(raw, str):
        raw = raw.strip()
        if raw.casefold() in {"", "null", "none", "<none>", "[]", "{}"} or SNAPSHOT_UNKNOWN.match(raw):
            return "unknown"
        if TOOL_ERROR.match(raw):
            return "error"
    return "observed"


# Extracted from the frozen cdea_control.py.
RESOURCE_NAME = r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?"


def inventory(raw):
    parsed = {}
    for name, parts in rows(raw, ["NAME", "READY", "STATUS", "RESTARTS"]).items():
        if len(parts) < 5 or not re.fullmatch(RESOURCE_NAME, name):
            continue
        ready = re.fullmatch(r"(\d+)/(\d+)", parts[1])
        restarted = re.fullmatch(r"\d+", parts[3])
        if not ready or not restarted:
            continue
        available, desired = map(int, ready.groups())
        parsed[name] = {"ready": available, "expected": desired,
                        "status": parts[2], "restarts": int(restarted[0])}
    return parsed


def scoped_warnings(raw, namespace, pod, owner, ref):
    if not named(raw, namespace, pod) or field(raw, "Controlled By") != f"ReplicaSet/{owner}":
        return []
    result = []
    for line in raw.splitlines():
        warning = re.match(r"^\s*Warning\s+([A-Za-z][A-Za-z0-9_-]*)\s+(.+)$", line)
        if not warning:
            continue
        detail = warning[0].strip()
        if len(detail) > 480:
            detail = f"{detail[:200]} … {detail[-260:]}"
        item = {"reason": warning[1], "excerpt": detail, "reference": ref, "namespace": namespace, "pod": pod}
        if item not in result:
            result.append(item)
    return result
