"""Local read coverage only. No owner, change, recovery or causal verdict."""
from collections import Counter
from decimal import Decimal, InvalidOperation
from asrs_scheduling import CORDON, CORDON_TAINT, TAINT, event_counts
from observation_helpers import label_map, resource_type
from placement_observations import displayed_values, parse_tolerations, parse_node_taints, tolerated


def grounded_partition(pod, raw, cluster):
    """Only reuse when each live node has exactly one independently matched blocker.

    Disjunctive event phrases (e.g. affinity OR selector) lack a unique predicate.
    A matching count alone, partial snapshot, or overlap never suffices.
    """
    events = pod.get("scheduler_events", [])
    if (not cluster or not events or pod.get("status") != "Pending"
            or any(e != events[0] for e in events)
            or cluster["count"] != len(cluster["nodes"]) or events[0]["nodes"] != cluster["count"]):
        return None
    fields = displayed_values(raw, "Node-Selectors")
    selectors = label_map(",".join(fields)) if fields else ({} if fields == [] else None)
    rules = parse_tolerations(raw)
    if rules is None or selectors is None:
        return None
    reported = Counter()
    for part in events[0]["restrictions"]:
        counts, taints, unknown = event_counts([part])
        if unknown or len(counts) != 1 or len(taints) > 1:
            return None
        kind, n = next(iter(counts.items()))
        if kind == CORDON:
            reported[("cordon", "")] += n
        elif kind == TAINT and taints:
            reported[("taint", taints[0])] += n
        else:
            return None
    observed = Counter()
    seen = set()
    for node in cluster["nodes"]:
        taints = parse_node_taints(node["taints"])
        if (node["name"] in seen or node.get("status") != "Ready" or taints is None
                or any(node["labels"].get(k) != v for k, v in selectors.items())):
            return None
        seen.add(node["name"])
        active = [(k, v, e) for k, v, e in taints if e in ("NoSchedule", "NoExecute")
                  and not tolerated((k, v, e), rules)]
        if len(active) != 1:
            return None
        key, val, effect = active[0]
        if key == CORDON_TAINT and effect == "NoSchedule":
            observed[("cordon", "")] += 1
        else:
            observed[("taint", key + ": " + val)] += 1
    return len(seen) if seen and observed == reported else None


def displayed_agreement(ledger, candidate, info, wire):
    """Skip a same-field detail only on exact recent-event/inventory agreement.
    No change to any validator verdict, historical claim or exclusion status.
    """
    from asrs_creation_certificate import rejection, value
    from asrs_quota_context import inventory, KINDS
    from asrs_snapshot import creation_view
    args = wire["arguments"]
    context = info.get("quota_capture_context") or {}
    if (wire["tool"] != "DescribeResource" or resource_type(args) not in KINDS
            or args.get("namespace") != ledger.namespace or not args.get("name")
            or context.get("state") != "details_required"
            or context.get("quota_names") != [args["name"]] or not info.get("deployment")):
        return False
    view = creation_view(ledger, workload=info["deployment"])
    rows = (view.get("readout") or {}).get("failed_create") or []
    events = info.get("recorded_rejections") or []
    if not rows or len(rows) != len(events) or not view.get("shortfall"):
        return False
    cause = candidate.identity.partition("@")[0]
    recent = [rejection(line, cause) for line, event in zip(rows, events, strict=True)
              if not event.get("definitely_older_than_an_observed_rejection")]
    if not recent or not recent[0] or any(sig != recent[0] for sig in recent):
        return False
    sig = recent[0]
    if sig["quota"] != args["name"]:
        return False
    table = inventory(ledger.raw(wire["basis"])) or {}
    fields = table.get(sig["quota"], {})
    dim = sig["dimension"]
    if set(fields) != {dim}:
        return False
    try:
        observed = [value(raw, dim) for raw in fields[dim]]
        return observed == [Decimal(sig["used"]), Decimal(sig["hard"])]
    except (InvalidOperation, ValueError, TypeError):
        return False
