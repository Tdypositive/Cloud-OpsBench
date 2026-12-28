"""Pure placement observation predicates, preserved from frozen sources.

scope_gate.py SHA256: de2b91230c4a0462eb03f935f5029e0dd750c23e8887c0b9665ff0bc54aff47d
mechanism_evidence.py SHA256: 0d72bfd466e932419fb54ae2a78c9a090fde204d3cf9ae28dd771bc1e955ee86
No predicate or acceptance semantics changed by this extraction.
"""
import re
import yaml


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
