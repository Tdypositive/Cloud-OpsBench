"""Cross-check captured quota inventory and named quota descriptions.

This is a displayed-state comparison, not an admission-attempt certificate.
Missing, partial, malformed or conflicting returns never prove absence.
"""
import re

KINDS = {"resourcequota", "resourcequotas"}
NAME = r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?"
DIMENSION = r"[a-zA-Z0-9][a-zA-Z0-9./_-]*"
PAIR = re.compile(rf"({DIMENSION}):\s*([^\s,\/]+)/([^\s,\/]+)")


def inventory(raw):
    lines = raw.splitlines()
    if not lines or lines[0].split() != ["NAME", "AGE", "REQUEST", "LIMIT"]:
        return None
    result = {}
    for line in lines[1:]:
        if not line.strip():
            continue
        m = re.fullmatch(rf"({NAME})\s+(\S+)\s+(.+)", line.strip())
        if not m or m[1] in result:
            return None
        entries = {}
        rest = m[3].strip()
        for match in PAIR.finditer(rest):
            if match[1] in entries:
                return None
            entries[match[1]] = [match[2], match[3]]
        if not entries or PAIR.sub("", rest).strip(" ,\t"):
            return None
        result[m[1]] = entries
    return result or None


def description(raw, namespace, name):
    from observation_helpers import named
    if not named(raw, namespace, name):
        return None
    lines = raw.splitlines()
    headers = [i for i, line in enumerate(lines) if line.split() == ["Resource", "Used", "Hard"]]
    if len(headers) != 1:
        return None
    result = {}
    for line in lines[headers[0]+1:]:
        if not line.strip() or re.fullmatch(r"[\s-]+", line):
            continue
        parts = line.split()
        if (len(parts) != 3 or not re.fullmatch(DIMENSION, parts[0])
                or parts[0] in result or ":" in parts[0]):
            return None
        result[parts[0]] = parts[1:]
    return result or None


def captured_quota_inventory(observed, namespace, binding_refs, anchor):
    """Return only cross-checked displayed dimensions and anchored missing reads."""
    from asrs_scheduling import check
    rows = [r for r in observed.values() if r.arguments.get("namespace") == namespace
            and r.arguments.get("resource_type") in KINDS]
    lists = [r for r in rows if r.tool == "GetResources"
             and not any(r.arguments.get(k) for k in ("name","label_selector","show_labels","output_wide","output_yaml"))]
    report = {"scope":"captured_displayed_quota_dimensions_only",
              "attempt_coverage":"unverified","state":"inventory_unavailable",
              "refs": sorted(binding_refs), "next_checks": [], "dimensions": []}
    if not lists:
        report["next_checks"] = [check("GetResources", {"resource_type":"resourcequota",
            "namespace":namespace}, anchor, "The captured quota inventory enumerates displayed resource dimensions.",
            "The returned data does not establish a cross-checkable quota inventory.")]
        return report
    parsed = [inventory(r.text) for r in lists]
    if any(p is None for p in parsed) or any(p != parsed[0] for p in parsed):
        report["state"] = "inventory_unverified_or_conflicting"
        return report
    values = parsed[0]
    refs = set(binding_refs) | {r.id for r in lists}
    report.update(state="details_required", quota_names=sorted(values), refs=sorted(refs))
    described = [r for r in rows if r.tool == "DescribeResource" and r.arguments.get("name")]
    if any(r.arguments["name"] not in values for r in described):
        report["state"] = "inventory_detail_disagreement"
        return report
    for name, dimensions in sorted(values.items()):
        matching = [r for r in described if r.arguments.get("name") == name]
        if not matching:
            report["next_checks"].append(check("DescribeResource",
                {"resource_type":"resourcequota","namespace":namespace,"name":name}, lists[-1].id,
                "The named quota detail agrees with the captured inventory's displayed dimensions.",
                "The named quota detail disagrees or does not establish the displayed dimensions."))
            continue
        if any(description(r.text, namespace, name) != dimensions for r in matching):
            report.update(state="inventory_detail_disagreement", next_checks=[])
            return report
        refs.update(r.id for r in matching)
    if report["next_checks"]:
        return report
    report.update(state="cross_checked_displayed_inventory", refs=sorted(refs),
                  dimensions=sorted({k for d in values.values() for k in d}),
                  quota_values=values)
    return report
