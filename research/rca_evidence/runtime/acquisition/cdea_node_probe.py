"""Optional diagnostic probe for a single node in a joint placement cover.

The request is constructed from earlier receipts alone. It has no authority
to change B/M/L/X, rank causes, submit, or automatically execute a read.
"""
import re
from asrs_scheduling import CORDON, SELECTOR, TAINT, check
from cdea_actions import select_check
from cdea_placement_contrast import _observed, _scopes, _template


def exclusive_cordon(domain, cordon, others):
    """Cordon alone blocks this node among the displayed predicates."""
    if not cordon or not cordon < domain or not others < domain:
        return None
    if cordon | others != domain or len(cordon - others) != 1:
        return None
    return next(iter(cordon - others))


def opportunity(ledger, registry):
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return None
    observed = _observed(ledger)
    options = []
    for _, info, scope, app, _, refs, domain, blocks in _scopes(ledger, ledger.evaluated):
        if info.get("unclassified_restrictions"):
            continue
        inventory = [ref for ref in refs if observed[ref]["tool"] == "GetClusterConfiguration"]
        if len(inventory) != 1:
            continue
        others = set(blocks[SELECTOR]) | set(blocks[TAINT])
        template = _template(ledger, info, app, observed, refs)
        if template:
            others.update(template[0])
            refs = refs | template[1]
        node = exclusive_cordon(domain, set(blocks[CORDON]), others)
        if not node:
            continue
        candidate = check("DescribeResource", {"resource_type": "nodes", "name": node},
                          inventory[0], "Same-node events show a transition to unschedulable.",
                          "The current node state or event order contradicts that transition.")
        wire, _ = select_check([candidate], ledger, registry)
        if wire:
            options.append(dict(scope=list(scope), refs=sorted(refs), node=node, wire=wire,
                                template_used=bool(template)))
    return options[0] if len(options) == 1 else None


def age_bounds(age):
    # Last displayed occurrence, with one display unit of uncertainty.
    if not re.fullmatch(r"(?:[0-9]{1,8}[dhms]){1,4}", age):
        return None
    units = {"d":86400, "h":3600, "m":60, "s":1}
    parts = [(int(n), units[k]) for n,k in re.findall(r"(\d+)([dhms])", age)]
    if any(a[1] <= b[1] for a,b in zip(parts,parts[1:])):
        return None
    seconds = sum(n*unit for n,unit in parts)
    width = parts[-1][1]
    return [max(0,seconds-width), seconds+width]


def node_history(raw, node):
    """Order two kubelet events only inside one exact node description."""
    def result(status, **details):
        return dict(status=status, **details)
    if not isinstance(raw, str) or not node or not isinstance(node,str):
        return result("unavailable")
    if re.findall(r"(?m)^Name:[ \t]*(\S+)[ \t]*$", raw) != [node]:
        return result("identity_unverified")
    state = re.findall(r"(?m)^Unschedulable:[ \t]*(\S+)[ \t]*$", raw)
    if state not in (["true"], ["false"]):
        return result("state_unverified")
    parts = re.split(r"(?m)^Events:[ \t]*", raw)
    if len(parts) != 2:
        return result("events_unavailable")
    rows = {}
    for line in parts[1].splitlines():
        if not re.search(r"\bNode(?:Not)?Schedulable\b",line):
            continue
        match = re.fullmatch(
            r"\s*Normal\s+(Node(?:Not)?Schedulable)\s+(\S+)"
            r"(?:\s+\(x[1-9]\d* over (?:\d+[dhms])+\))?\s+kubelet\s+Node\s+"
            + re.escape(node) + r"\s+status is now:\s+\1\s*", line)
        if not match or match[1] in rows:
            return result("ambiguous_event")
        interval = age_bounds(match[2])
        if interval is None:
            return result("invalid_age")
        rows[match[1]] = interval
    if len(rows) != 2:
        return result("no_pair", rows=rows)
    yes, no = rows["NodeSchedulable"], rows["NodeNotSchedulable"]
    if yes[0] > no[1]:
        disabled = True
    elif no[0] > yes[1]:
        disabled = False
    else:
        return result("order_unknown", rows=rows)
    if disabled != (state == ["true"]):
        return result("state_conflict", rows=rows)
    return result("toward_disabled" if disabled else "toward_enabled", rows=rows)
