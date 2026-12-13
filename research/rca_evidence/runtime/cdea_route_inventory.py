"""CDEA-only admission of a missing Service route check from scoped receipts."""
from asrs_snapshot import evaluate_snapshot, evaluate_snapshot_candidates
from asrs_workload import (SERVICE_CAUSES, app_pods, bound_pod, ready_pod,
                           service_inventory_refs)
from asrs_scheduling import observed_rows
from observation_helpers import action_key


def direct_route_refs(ledger, app, rows):
    # The existing validator anchors exact inventory names without treating
    # them as ownership. Narrow this CDEA route to direct Services and
    # reject conflicting repeats even when only one response lists the app.
    refs = set(service_inventory_refs(ledger, app))
    versions = {}
    for entry, raw in rows:
        if entry["tool"]=="GetResources" and entry["args"].get("namespace")==ledger.namespace:
            versions.setdefault(action_key(entry["tool"],entry["args"]),set()).add(raw)
    return sorted(e["step"] for e,raw in rows if e["step"] in refs and e["step"]!=0
                  and not e.get("error")
                  and len(versions.get(action_key(e["tool"],e["args"]),()))==1
                  and not any(line.split()[:2]==[app,"ExternalName"]
                              for line in raw.splitlines()[1:]))


def evaluate_cdea_candidates(ledger, component, rules):
    """A validated ready workload and exact Service list entry admit a read.

    The read must still establish selector, endpoint or listener evidence.
    This does not grant any B/M/L finding, declare competition, or infer
    request impact from the Service name; ASRS uses its separate evaluator.
    """
    evaluated = evaluate_snapshot_candidates(ledger, [], component, rules, observable=True)
    existing = {candidate.identity for candidate,_ in evaluated}
    apps = {app for _,pod in ledger.facts("pod") if pod["status"]=="Running"
            and isinstance(app := (pod.get("labels") or {}).get("app"), str)}
    if not apps:
        return evaluated
    rows = observed_rows(ledger)
    for app in sorted(apps):
        # The detail-backed path already exists. Do not replace its findings.
        if any(cause+"@app/"+app in existing for cause in SERVICE_CAUSES):
            continue
        refs = direct_route_refs(ledger, app, rows)
        if not refs:
            continue
        names = app_pods(ledger, app, state="Running")
        if len(names)!=1:
            continue
        b, pod = bound_pod(ledger, app, names[0], rows, {})
        if b.verdict!="supported" or 0 in b.positive or not ready_pod(pod):
            continue
        for cause in sorted(SERVICE_CAUSES):
            proposal = dict(root_cause=cause, fault_object="app/"+app)
            c, info = evaluate_snapshot(ledger, proposal, component, rules, observable=True)
            # Only the validator's missing-detail path is eligible. If a
            # malformed/conflicting detail reached it, do not treat that as new.
            if any(check["tool"]=="DescribeResource"
                   and check["arguments"]==dict(namespace=ledger.namespace,
                                               resource_type="services", name=app)
                   for check in info["next_checks"]) and c.binding.verdict=="unknown":
                evaluated.append((c,dict(info,candidate_source="observed",
                                         cdea_route_inventory_refs=refs)))
    return evaluated
