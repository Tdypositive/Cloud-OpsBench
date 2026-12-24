"""CDEA-only admission of a missing Service route check from scoped receipts."""
from asrs_snapshot import evaluate_snapshot
from asrs_workload import (SERVICE_CAUSES, app_pods, bound_pod, ready_pod,
                           service_inventory_refs, PORT, scoped_named_service_anchor)
from asrs_scheduling import observed_rows
from observation_helpers import action_key, service_arguments


def direct_route_refs(ledger, app, rows):
    # The existing validator anchors exact inventory names without treating
    # them as ownership. Narrow this CDEA route to direct Services and
    # reject conflicting repeats even when only one response lists the app.
    refs = set(service_inventory_refs(ledger, app))
    versions = {}
    for entry, raw in rows:
        if entry["tool"]=="GetResources" and entry["args"].get("namespace")==ledger.namespace:
            versions.setdefault(action_key(entry["tool"],service_arguments(entry["args"])),set()).add(raw)
    return sorted(e["step"] for e,raw in rows if e["step"] in refs and e["step"]!=0
                  and not e.get("error")
                  and len(versions.get(action_key(e["tool"],service_arguments(e["args"])),()))==1
                  and not any(line.split()[:2]==[app,"ExternalName"]
                              for line in raw.splitlines()[1:]))


def add_missing_route_candidates(evaluated, ledger, component, rules):
    """A validated ready workload and exact Service list entry admit a read.

    The read must still establish selector, endpoint or listener evidence.
    This does not grant any B/M/L finding, declare competition, or infer
    request impact from the Service name; ASRS uses its separate evaluator.
    """
    evaluated = list(evaluated)
    existing = {candidate.identity for candidate,_ in evaluated}
    apps = {app for _,pod in ledger.facts("pod") if pod["status"]=="Running"
            and isinstance(app := (pod.get("labels") or {}).get("app"), str)}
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

    # A typed named Service and its explicit same-app selector can propose a
    # template comparison before any backend is bound. Keep it separate
    # from candidate conditions and decline any contradictory Service views.
    anchors = {e["args"].get("name") for e,raw in rows
               if e["tool"]=="DescribeResource" and e["args"].get("namespace")==ledger.namespace
               and service_arguments(e["args"]).get("resource_type") == "services"
               and scoped_named_service_anchor(raw,ledger.namespace,e["args"].get("name"))}
    for app in sorted(anchors):
        if any(c.identity==PORT+"@app/"+app for c,_ in evaluated):
            continue
        c,info=evaluate_snapshot(ledger,dict(root_cause=PORT,fault_object="app/"+app),
                                 component,rules,observable=True)
        offers=info.get("named_route_template_prerequisite")
        if (offers and not info.get("next_checks")
                and all(c.conditions[k]=="unknown" for k in "BMLX")):
            evaluated.append((c,dict(info,candidate_source="observed",cdea_named_template_context=True,
                                     next_checks=offers,next_check_obligations=[])))
    return evaluated
