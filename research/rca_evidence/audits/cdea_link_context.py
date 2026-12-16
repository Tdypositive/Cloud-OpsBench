"""Offline separation of snapshot findings, state changes and trigger attribution.

This reads independent validators, never proposed narratives. Only a
local comparison can be credited here. Incident triggers are unassessed.
"""
from datetime import datetime
import re

from asrs_workload import top_field
from observation_helpers import resource_type


def restart(raw, namespace, pod):
    """Order one previous and current container execution within one Pod."""
    if (not isinstance(raw, str) or not namespace or not pod
            or top_field(raw, "Namespace") != namespace or top_field(raw, "Name") != pod
            or top_field(raw, "Status") != "Running"):
        return None
    parts = re.split(r"(?m)^Containers:[ \t]*\n", raw)
    if len(parts) != 2:
        return None
    body = re.split(r"(?m)^\S", parts[1], maxsplit=1)[0]
    names = re.findall(r"(?m)^  (\S+):[ \t]*$", body)
    if len(names) != 1 or not re.fullmatch(r"[a-z0-9][-a-z0-9]*", names[0]):
        return None
    fields = re.findall(r"(?m)^[ \t]+(State|Last State|Started|Finished|Restart Count):[ \t]*(.*)$", body)
    if [k for k, _ in fields] != ["State", "Started", "Last State", "Started", "Finished", "Restart Count"]:
        return None
    state, current, prior, start, finish, count = [v.strip() for _, v in fields]
    if state != "Running" or prior != "Terminated" or not re.fullmatch(r"[1-9][0-9]{0,9}", count):
        return None
    try:
        dates = [datetime.strptime(t, "%a, %d %b %Y %H:%M:%S %z") for t in (start, finish, current)]
    except ValueError:
        return None
    if dates != sorted(dates):
        return None
    return dict(pod=pod, container=names[0], count=int(count),
                previous_finished=dates[1].isoformat(), current_started=dates[2].isoformat())


def link_context(ledger):
    """Keep aggregate observations and same-Pod restarts out of the L column."""
    seen = {e["step"]: e for e in ledger.entries if e["status"] == "observed" and not e.get("error")}
    findings, aggregates, changes = {}, set(), {}
    for c, info in ledger.evaluated:
        if c.scope != "snapshot" or "conflict" in c.conditions.values():
            continue
        context = info.get("performance_context") or {}
        ref = context.get("source_ref")
        if (context.get("rows") and ref in seen and seen[ref]["tool"] == "GetAlerts"
                and context.get("status") in {"observed_aggregate", "observed_scoped_aggregate"}):
            aggregates.add(ref)
        if c.conditions["B"] != "supported" or not c.binding.positive <= seen.keys():
            continue
        pod = info.get("pod")
        if info.get("validator") == "snapshot_runtime" and pod:
            for ref in c.binding.positive:
                e = seen[ref]
                args = e["args"]
                if (e["tool"] == "DescribeResource" and resource_type(args) == "pods"
                        and args.get("namespace") == ledger.namespace and args.get("name") == pod):
                    event = restart(ledger.raw(ref), ledger.namespace, pod)
                    if event:
                        changes[ref] = event
        if c.conditions["M"] != "supported" or not c.mechanism.positive <= seen.keys():
            continue
        linked = c.conditions["L"] == "supported" and c.linkage.positive <= seen.keys()
        findings[c.identity] = dict(scope=info.get("link_scope"), mechanism=sorted(c.mechanism.positive),
                                    local_link=sorted(c.linkage.positive) if linked else [],
                                    limitation=info.get("link_limit"))
    return dict(findings=findings, aggregate_refs=sorted(aggregates),
                restarts=changes, incident_trigger="not_assessed")
