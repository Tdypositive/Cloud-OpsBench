"""Classify log references for optional discovery only. No causal verdicts."""
import re
from observation_helpers import decode_log, RESOURCE_NAME


def _records(raw):
    # The cache may serialize the pattern collection and each sample separately.
    if isinstance(raw, str):
        raw = decode_log(raw)
    if isinstance(raw, dict) and "patterns" in raw:
        patterns = raw["patterns"]
        if isinstance(patterns, list):
            for item in patterns:
                if isinstance(item, dict) and isinstance(item.get("sample"), str):
                    yield item["sample"]
        return
    if isinstance(raw, list):
        yield from raw
    else:
        yield raw


def log_roles(raw, target, namespace):
    """Return only explicit roles, never join separate samples or arbitrary metadata."""
    if not isinstance(target, str) or not re.fullmatch(RESOURCE_NAME, target):
        return []
    name = re.escape(target)
    host = name + r"(?:\." + re.escape(namespace) + r"\.svc(?:\.cluster\.local)?)?(?![\w.-])"
    dns = re.compile(r"\b(?:lookup|resolve|resolving)\s+" + host, re.I)
    peer = re.compile(r"\b(?:unabletoconnect on|failed to connect to|connection refused (?:by|on)|"
                      r"cannot connect to|could not connect to)\s+(?:https?://)?" + host, re.I)
    mention = re.compile(r"(?<![\w.-])" + name + r"(?![\w.-])")
    roles = set()
    for sample in _records(raw):
        if isinstance(sample, str) and sample.lstrip().startswith("{"):
            sample = decode_log(sample)
        if isinstance(sample, dict):
            if sample.get("namespace", namespace) != namespace:
                continue
            fields = [sample.get(k) for k in ("error", "message", "msg", "exception")]
        elif isinstance(sample, str):
            fields = [sample]
        else:
            continue
        for field in fields:
            if not isinstance(field, str):
                continue
            if dns.search(field):
                roles.add("lookup_target")
            if peer.search(field):
                roles.add("connection_target")
            if mention.search(field) and not (dns.search(field) or peer.search(field)):
                roles.add("text_only")
    return sorted(roles)
