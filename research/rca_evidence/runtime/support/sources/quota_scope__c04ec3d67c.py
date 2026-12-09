"""Scope a CPU quota claim to real failure events of the active controller."""

from pathlib import Path
import re
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
STUDY = HERE.parents[1]
SOURCE = STUDY / "GitHub研究分支预实验/端口对照接入预实验/source"
sys.path.insert(0, str(SOURCE))

from creation_failure import observed_creation, creation_readout, describe_field
from predicates import QUOTA_DIMENSIONS, quota_events
from scope_gate import ScopeFinding


CPU_QUOTA = "namespace_cpu_quota_exceeded"
QUOTA_SCOPE = "captured_active_replicaset_creation_rejection"
ATTEMPT = re.compile(r'Error creating: pods "([a-z0-9][a-z0-9.-]*)" is forbidden:', re.I)


def observations(ledger):
    snapshot = "single_observed_snapshot"
    return {e["step"]: SimpleNamespace(id=e["step"], snapshot_id=snapshot, tool=e["tool"],
                        arguments=e["args"], text=step.observation or "", status="recorded")
            for e, step in zip(ledger.entries, ledger.steps, strict=True) if e["status"] == "observed"}


def cpu_rejections(failed):
    attempts = []
    for row in failed:
        pod = ATTEMPT.search(row)
        numbers = quota_events(row)
        if (not pod or len(numbers) != 1 or numbers[0]["dimension"] not in QUOTA_DIMENSIONS[CPU_QUOTA]
                or not numbers[0]["exceeds"]):
            return []
        attempts.append({"pod": pod[1], **{k: v for k, v in numbers[0].items() if k != "quote"}})
    return attempts


def quota_finding(ledger, candidate):
    if candidate["root_cause"] != CPU_QUOTA:
        return None
    if candidate["fault_object"] != f"namespace/{ledger.namespace}":
        return ScopeFinding("unresolved", QUOTA_SCOPE, "The proposed namespace does not match the observed scope.")
    captured = observations(ledger)
    deployments = {row.arguments.get("name") for row in captured.values() if row.tool == "DescribeResource"
                   and row.arguments.get("resource_type") in ("deployment", "deployments", "deploy")
                   and row.arguments.get("namespace") == ledger.namespace and row.arguments.get("name")}
    bindings = [data for name in sorted(deployments)
                if (data := observed_creation(captured, "single_observed_snapshot", ledger.namespace, name))]
    if len(bindings) != 1:
        return ScopeFinding("unresolved", QUOTA_SCOPE, "One active failed workload must be bound in the namespace.")
    active, = bindings
    origin = active["deployment_observation"]
    readout = creation_readout(captured, active)
    if not readout:
        return ScopeFinding("unresolved", QUOTA_SCOPE, "Inspect the owning active ReplicaSet's creation rejections.", (origin,))
    ref = readout["replicaset_observation"]
    raw = captured[ref].text
    counts = re.fullmatch(r"(\d+) current / (\d+) desired", describe_field(raw, "Replicas") or "")
    if not counts or int(counts[1]) >= int(counts[2]) or int(counts[2]) != active["desired_replicas"]:
        return ScopeFinding("unresolved", QUOTA_SCOPE, "The owning controller lacks a consistent outstanding replica demand.",
                            (origin, ref))
    attempts = cpu_rejections(readout["failed_create"])
    if not attempts:
        if any(e["dimension"] in QUOTA_DIMENSIONS[CPU_QUOTA] and e["exceeds"] for e in readout["quota_arithmetic"]):
            return ScopeFinding("competing", QUOTA_SCOPE,
                                "Some active controller rejections exceed CPU quota; other observed rejections require review.",
                                (origin, ref))
        return ScopeFinding("unresolved", QUOTA_SCOPE, "The recorded rejections do not establish a CPU quota shortfall.",
                            (origin, ref))
    if len({(row["quota"], row["dimension"]) for row in attempts}) != 1:
        return ScopeFinding("competing", QUOTA_SCOPE, "The recorded CPU rejections use different quota items.", (origin, ref))
    return ScopeFinding("supported", QUOTA_SCOPE,
                        "The active ReplicaSet's recorded rejections show that used plus requested CPU exceeds one quota.",
                        (origin, ref), {"deployment": active["workload"], "replicaset": active["replicaset"],
                                       "namespace": ledger.namespace, "current_replicas": int(counts[1]),
                                       "desired_replicas": int(counts[2]), "attempts": attempts,
                                       "incident_link": "unverified"})
