"""Positive log and dependency context; no causal or negative promotion.

All inputs are admitted native tool responses, never hidden metric series,
case labels or source code. Results contain no log text or peer identities.
"""
import re
from observation_helpers import decode_log

# Require explicit structured warning/error records, not keywords in arbitrary
# request payloads or normal informational logs.
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\S+\s+")
_RUNTIME_EXCEPTION = re.compile(r"\b(?:NullPointerException|IndexOutOfBoundsException|"
    r"ZeroDivisionError|TypeError|ReferenceError|segmentation fault|"
    r"panic: runtime error)\b", re.I)
_RPC = re.compile(r"\b(?:rpc error|grpc)\b", re.I)
_CANCEL = re.compile(r"\b(?:context cancelle?d|code\s*=\s*cancel(?:led|ed))\b", re.I)
_DEADLINE = re.compile(r"\b(?:deadline exceeded|DeadlineExceeded)\b", re.I)


def log_context(value, *, summary=False):
    """Extract positive indications only; empty or unparsed is never normal."""
    raw = decode_log(value) if isinstance(value, str) else value
    if summary:
        if not isinstance(raw, dict):
            return {"status":"unverified","signals":[]}
        total, errors, patterns = (raw.get(k) for k in ("total_log_count","total_errors","patterns"))
        if (type(total) is not int or type(errors) is not int
                or not 0 < errors <= total or not isinstance(patterns,list) or not patterns
                or any(not isinstance(p,dict) or type(p.get("count")) is not int
                       or p["count"] <= 0 or not isinstance(p.get("sample"),str) for p in patterns)
                or sum(p["count"] for p in patterns) != errors):
            return {"status":"unverified","signals":[]}
        records = [p["sample"] for p in patterns]
    elif isinstance(raw,list) and raw and all(isinstance(x,str) for x in raw):
        records = raw
    else:
        return {"status":"unverified","signals":[]}
    signals, parsed = set(), 0
    for record in records:
        text = _TIMESTAMP.sub("",record,count=1)
        data = decode_log(text)
        if not isinstance(data,dict):
            continue
        level = data.get("severity",data.get("level"))
        msg = data.get("message",data.get("msg"))
        if not isinstance(level,str) or not isinstance(msg,str):
            continue
        parsed += 1
        if level.lower() not in {"warn","warning","error","fatal","critical"}:
            continue
        if _RUNTIME_EXCEPTION.search(msg):
            signals.add("explicit_runtime_exception")
        if _RPC.search(msg) and _CANCEL.search(msg):
            signals.add("rpc_cancelled")
        if _RPC.search(msg) and _DEADLINE.search(msg):
            signals.add("rpc_deadline")
    return {"status":"positive_error_summary" if summary else "structured_logs" if parsed else "unparsed_logs",
            "signals":sorted(signals)}


def dependency_context(raw, name):
    """Validate exact enclosing service and displayed leaf/tree syntax.

    The graph is a static topology, not a record of an actual request.
    """
    if not isinstance(raw,str):
        return "unverified"
    lines = raw.strip().splitlines()
    if len(lines)<4 or lines[0] not in {f"[Service]: {name}", f"[Service]: {name} (Entrypoint)"}:
        return "unverified"
    if not lines[1].startswith("[Upstream (Called By)]:") or lines[2] != "[Downstream (Calls)]:":
        return "unverified"
    if lines[3:] in [["(None - Leaf Service)"],["(None - Leaf Database)"]]:
        return "displayed_leaf"
    if lines[3] == name and any(re.match(r"^(?:├──|└──)\s+\S+",line) for line in lines[4:]):
        return "displayed_downstream"
    return "unverified"
