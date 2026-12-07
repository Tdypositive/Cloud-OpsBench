"""Snapshot-only ASRS validators. Never use benchmark labels or request receipts.

Quota linkage here means captured controller creation rejection -> replica
shortfall, not attribution to a historical user request. Coverage of other
faults is not established by an event message or a static rule list.
"""
from decimal import Decimal
import re

from asrs_decision import Candidate, Finding

QUOTA_CAUSES = {
    "namespace_cpu_quota_exceeded",
    "namespace_memory_quota_exceeded",
    "namespace_pod_quota_exceeded",
}


def describe_sources(observed, namespace, kinds, name):
    return [row for row in observed.values() if row.tool == "DescribeResource"
            and row.arguments.get("namespace") == namespace
            and row.arguments.get("resource_type") in kinds
            and row.arguments.get("name") == name]


def quota_conditions(ledger, proposal):
    # Use the archived, already tested raw observation adapters until they
    # are independently migrated. They never inspect the case answer.
    from quota_scope import observations, ATTEMPT
    from creation_failure import observed_creation, creation_readout, describe_field, DEPLOYMENTS, REPLICASETS
    from predicates import QUOTA_DIMENSIONS, quota_events

    cause = proposal["root_cause"]
    namespace = ledger.namespace
    identity = f"{cause}@{proposal['fault_object']}"
    b = m = l = x = Finding()
    info = {"validator": "snapshot_quota", "link_scope": "captured_replica_shortfall",
            "coverage": "unverified", "next_checks": []}

    def finish():
        return Candidate(identity, "snapshot", b, m, l, x), info

    if proposal["fault_object"] != f"namespace/{namespace}":
        info["reason"] = "namespace_not_bound"
        return finish()
    observed = observations(ledger)
    names = {row.arguments["name"] for row in observed.values()
             if row.tool == "DescribeResource" and row.arguments.get("namespace") == namespace
             and row.arguments.get("resource_type") in DEPLOYMENTS and row.arguments.get("name")}
    conflicts = {row.id for name in names
                 if len({r.text for r in describe_sources(observed, namespace, DEPLOYMENTS, name)}) > 1
                 for row in describe_sources(observed, namespace, DEPLOYMENTS, name)}
    if conflicts:
        b = Finding(source_conflicts=frozenset(conflicts))
        info["reason"] = "conflicting_deployment_observations"
        return finish()
    bindings = [binding for name in sorted(names)
                if (binding := observed_creation(observed, "single_observed_snapshot", namespace, name))]
    if len(bindings) != 1:
        info["reason"] = "unique_failed_workload_not_bound"
        return finish()
    active, = bindings
    ref = active["deployment_observation"]
    info.update(deployment=active["workload"], replicaset=active["replicaset"])
    replicas = describe_sources(observed, namespace, REPLICASETS, active["replicaset"])
    if len({row.text for row in replicas}) > 1:
        refs = frozenset(row.id for row in replicas)
        b = m = l = Finding(source_conflicts=refs)
        info["reason"] = "conflicting_replicaset_observations"
        return finish()
    if not replicas:
        info["next_checks"] = [{"tool": "DescribeResource",
            "arguments": {"namespace": namespace, "resource_type": "replicaset", "name": active["replicaset"]},
            "basis": ref, "supports": "The active ReplicaSet records scoped creation rejection.",
            "challenges": "The active ReplicaSet does not establish the proposed rejection."}]
        return finish()
    # Identity binding does not require a quota event to be present.
    rs = replicas[-1]
    if (describe_field(rs.text, "Name") != active["replicaset"]
            or describe_field(rs.text, "Namespace") != namespace
            or describe_field(rs.text, "Controlled By") != f"Deployment/{active['workload']}"):
        info["reason"] = "replicaset_owner_not_bound"
        return finish()
    refs = frozenset({ref, rs.id})
    b = Finding(refs)
    readout = creation_readout(observed, active)
    if not readout:
        return finish()
    witnessed = set()
    for line in readout["failed_create"]:
        if not ATTEMPT.search(line):
            continue
        for event in quota_events(line):
            values = [Decimal(event[k]) for k in ("requested", "used", "hard")]
            if not event["exceeds"] or values[0] <= 0 or min(values[1:]) < 0:
                continue
            if event["dimension"] in QUOTA_DIMENSIONS["namespace_pod_quota_exceeded"] and any(v % 1 for v in values):
                continue
            witnessed.add(event["dimension"])
    info["exceeded_dimensions"] = sorted(witnessed)
    own = witnessed & QUOTA_DIMENSIONS[cause]
    if own:
        m = Finding(refs)
    count = re.fullmatch(r"(\d+) current / (\d+) desired", describe_field(rs.text, "Replicas") or "")
    shortfall = bool(count and int(count[1]) < int(count[2]) == active["desired_replicas"])
    if own and shortfall:
        l = Finding(refs)
    if shortfall:
        rivals = sorted(k for k in QUOTA_CAUSES - {cause} if witnessed & QUOTA_DIMENSIONS[k])
        if rivals:
            x = Finding(negative=refs)
            info["supported_rivals"] = rivals
    # Never certify exclusion from the absence of another event.
    return finish()


def component_conditions(ledger, proposal, component, rule):
    from quota_scope import observations
    identity = f"{proposal['root_cause']}@{proposal['fault_object']}"
    b = m = l = x = Finding()
    node = proposal["fault_object"].removeprefix("node/")
    info = {"validator": "snapshot_component", "link_scope": "unverified", "coverage": "unverified",
            "next_checks": []}
    if proposal["fault_object"] == node or not node:
        return Candidate(identity, "snapshot", b, m, l, x), info
    readings = {}
    for ref, row in observations(ledger).items():
        if (row.tool == "CheckNodeServiceStatus" and row.arguments.get("node_name") == node
                and row.arguments.get("service_name") == rule.component):
            status = component.service_state(row)
            if status:
                readings.setdefault(status, set()).add(ref)
    refs = frozenset().union(*readings.values())
    if refs:
        b = Finding(refs)
    info["instance_states"] = sorted(readings)
    scope = component.component_scope(ledger, proposal, rule)
    info["function_status"] = scope.details.get("function_status", "unknown")
    if len(readings) > 1:
        m = Finding(source_conflicts=refs)
    elif scope.status == "supported":
        m = Finding(frozenset(scope.refs))
    elif scope.status == "refuted":
        m = Finding(negative=frozenset(scope.refs))
    elif scope.status == "competing" and scope.refs:
        m = Finding(source_conflicts=frozenset(scope.refs))
    # Local stopped status alone does not establish function unavailability.
    # A separate event linkage validator is required for L.
    return Candidate(identity, "snapshot", b, m, l, x), info


def evaluate_snapshot(ledger, proposal, component, rules):
    cause = proposal["root_cause"]
    if cause in QUOTA_CAUSES:
        candidate, info = quota_conditions(ledger, proposal)
    elif cause in rules:
        candidate, info = component_conditions(ledger, proposal, component, rules[cause])
    else:
        candidate = Candidate(f"{cause}@{proposal['fault_object']}", "snapshot",
                              Finding(), Finding(), Finding(), Finding())
        info = {"validator": "uncovered", "coverage": "unverified", "next_checks": []}
    findings = (candidate.binding, candidate.mechanism, candidate.linkage, candidate.exclusion)
    return candidate, dict(info, candidate=candidate.identity,
        conditions={k: {"verdict": f.verdict.value, "positive": sorted(f.positive),
                        "negative": sorted(f.negative), "source_conflicts": sorted(f.source_conflicts)}
                    for k, f in zip("BMLX", findings)})
