"""Build bounded, source-referenced statements about the captured scheduling domain."""

from asrs_scheduling import CORDON_TAINT


def comparison(r, nodes):
    """Only complete witnesses support a conditional statement. Never rank."""
    if (
        not r
        or r.get("incident_order") != "unknown"
        or r.get("strict_exclusion") is not False
        or type(nodes) is not int
        or nodes < 2
    ):
        return None
    disabled = r.get("disabled")
    if type(disabled) is not int or not 0 < disabled < nodes:
        return None
    result = r.get("result")
    if r.get("kind") == "selector":
        if (
            result != "matches_disabled"
            or r.get("transition") != "toward_disabled"
            or r.get("matched") != 1
            or r.get("ordinary_taint_blockers") != 0
        ):
            return None
        return dict(
            observed=f"1 of {nodes} captured nodes matches the selector. That node is cordoned. "
            "A transition to disabled is recorded. No independent ordinary taint blocker was identified.",
            assume="Hold other facts fixed. Test only the selector and cordon predicates, relaxing one at a time.",
            implication=f"Uncordoning the match admits 1 node. Dropping the selector admits {nodes - disabled} node(s).",
            distinction=f"Identify the blocker on the matching node. Count {CORDON_TAINT}:NoSchedule as the cordon signal only once.",
            unresolved="Other checks may still prevent scheduling. Receipt ages cannot establish incident order.",
        )
    if r.get("kind") != "topology":
        return None
    d, want = r.get("domains"), r.get("desired")
    left, seen = r.get("remaining"), r.get("verified_remaining")
    seen_off = r.get("verified_disabled")
    if (
        any(type(k) is not int for k in (d, want, left, seen, seen_off))
        or not 1 <= d <= nodes
        or want < 1
        or left != nodes - disabled
        or not 0 < seen <= left
        or not 0 <= seen_off <= disabled
    ):
        return None
    bound = r.get("shortfall_lower_bound")
    if result == "self_capacity" and type(bound) is int and bound == want - d > 0:
        return dict(
            observed=f"{want} desired replicas, {d} captured topology domains. Required anti-affinity matches the template itself.",
            assume="Hold the captured domains fixed and apply that template to every desired replica.",
            implication=f"Even with all nodes enabled, at least {bound} replica(s) lack a distinct domain.",
            unresolved="Cordon may still contribute to the observed shortfall.",
        )
    if (
        result == "occupied_all"
        and seen == left
        and seen_off == disabled
        and (bound is None or (type(bound) is int and bound == 0))
    ):
        return dict(
            observed=f"All {d} captured topology domains have a verified anti-affinity conflict, including those of cordoned nodes.",
            assume="Hold the required rule, topology and conflicting Pods fixed.",
            implication="Even with all nodes enabled, this Pod has no conflict-free captured domain.",
            unresolved="When the rule or the conflicting Pods took effect is unknown.",
        )
    return None


def compact(r, nodes, pod_step):
    """Same guards and live references, with both limitations and the assumption retained."""
    if not comparison(r, nodes) or pod_step not in r["refs"]:
        return None
    n = r["disabled"]
    if r["result"] == "matches_disabled":
        body = (
            f"1/{nodes} nodes matches. It became cordoned. Count its unschedulable taint once. "
            "No separate ordinary taint blocker seen. For these two filters alone, "
            f"uncordoning admits 1 node, dropping the selector admits {nodes - n}. "
            "Other filters may block. Ages cannot order the incident."
        )
    elif r["result"] == "self_capacity":
        body = (
            f"Required self anti-affinity, {r['desired']} desired replicas. "
            f"With this template and {r['domains']} domains fixed, enabling all nodes "
            f"leaves a shortfall of at least {r['shortfall_lower_bound']}. Cordon may still contribute."
        )
    elif r["result"] == "occupied_all":
        body = (
            f"Conflicts verified in all {r['domains']} domains including cordoned locations. "
            "With rule, topology and peers fixed, enabling all nodes leaves no open domain."
        )
    else:
        return None
    return dict(
        refs=r["refs"],
        pending_pod_step=pod_step,
        test=body,
        limit="Snapshot only. Trigger unknown. No sole cause or exclusion.",
    )
