"""Check a recorded quota rejection using the supported resource dimensions."""

from decimal import Decimal
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ENTRY = HERE.parent / "v3.1控制器路由在线验收"
sys.path.insert(0, str(ENTRY))

from controller_online import ControllerASRS
from quota_scope import (ATTEMPT, CPU_QUOTA, QUOTA_DIMENSIONS, QUOTA_SCOPE, ScopeFinding,
                         creation_readout, describe_field, observations, observed_creation, quota_events)


POD_QUOTA = "namespace_pod_quota_exceeded"
VERIFIERS = (CPU_QUOTA, POD_QUOTA)


def quota_by_dimension(ledger, candidate):
    mechanism = candidate["root_cause"]
    if mechanism not in VERIFIERS:
        return None
    if candidate["fault_object"] != f"namespace/{ledger.namespace}":
        return ScopeFinding("unresolved", QUOTA_SCOPE, "The proposed namespace differs from the observations.")
    observed = observations(ledger)
    deployments = {row.arguments["name"] for row in observed.values()
                   if row.tool == "DescribeResource" and row.arguments.get("resource_type") in ("deployments", "deployment", "deploy")
                   and row.arguments.get("namespace") == ledger.namespace and row.arguments.get("name")}
    bindings = [row for name in sorted(deployments)
                if (row := observed_creation(observed, "single_observed_snapshot", ledger.namespace, name))]
    if len(bindings) != 1:
        return ScopeFinding("unresolved", QUOTA_SCOPE, "The failed workload and active controller still need a unique binding.")
    active, = bindings
    ref = active["deployment_observation"]
    rejected = creation_readout(observed, active)
    if not rejected:
        return ScopeFinding("unresolved", QUOTA_SCOPE, "The active ReplicaSet's own rejections are required.", (ref,))
    rs = rejected["replicaset_observation"]
    refs = (ref, rs)
    count = re.fullmatch(r"(\d+) current / (\d+) desired", describe_field(observed[rs].text, "Replicas") or "")
    if not count or int(count[1]) >= int(count[2]) or int(count[2]) != active["desired_replicas"]:
        return ScopeFinding("unresolved", QUOTA_SCOPE, "The controller and outstanding replica request were not consistent.", refs)
    dimensions = QUOTA_DIMENSIONS[mechanism]
    attempts = []
    for row in rejected["failed_create"]:
        pod = ATTEMPT.search(row)
        values = quota_events(row)
        record = values[0] if len(values) == 1 else None
        if (not pod or not record or not record["exceeds"] or record["dimension"] not in dimensions
                or (mechanism == POD_QUOTA and any(Decimal(record[key]) % 1 for key in ("requested", "used", "hard")))):
            continue
        attempts.append({"pod": pod[1], **{k: v for k, v in record.items() if k != "quote"}})
    if not attempts:
        return ScopeFinding("unresolved", QUOTA_SCOPE, "No recorded rejection proves the proposed quota dimension exceeded its limit.", refs)
    if (len(attempts) != len(rejected["failed_create"])
            or len({(event["quota"], event["dimension"]) for event in attempts}) != 1):
        return ScopeFinding("competing", QUOTA_SCOPE, "Other recorded creation rejections or quota items still need review.", refs)
    return ScopeFinding("supported", QUOTA_SCOPE,
                        "The active ReplicaSet rejected creation because observed usage plus the request exceeded one quota item.",
                        refs, {"deployment": active["workload"], "replicaset": active["replicaset"],
                               "namespace": ledger.namespace, "current_replicas": int(count[1]),
                               "desired_replicas": int(count[2]), "attempts": attempts,
                               "incident_link": "unverified"})


class DimensionASRS(ControllerASRS):
    def __init__(self, *args, settings, review_model, controller_route):
        super().__init__(*args, settings=settings, review_model=review_model, controller_route=controller_route)
        existing = self.base_scope
        self.base_scope = lambda ledger, candidate: quota_by_dimension(ledger, candidate) or existing(ledger, candidate)
