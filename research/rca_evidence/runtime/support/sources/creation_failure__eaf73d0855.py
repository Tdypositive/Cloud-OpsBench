"""Follow an observed creation failure from a Deployment to its active ReplicaSet."""

import re

from predicates import deployment_desired, quota_events


DEPLOYMENTS = {"deployment", "deployments", "deploy"}
REPLICASETS = {"replicaset", "replicasets", "rs"}
FAILED_CREATE = re.compile(r"(?m)^\s*ReplicaFailure\s+True\s+FailedCreate\s*$")


def describe_field(text, name):
    values = re.findall(rf"(?m)^{re.escape(name)}:[ \t]*([^\r\n]+)", text)
    return values[0].strip() if len(values) == 1 else None


def active_creation(records, hypothesis):
    question = records.get("question")
    namespace = hypothesis.bindings.get("namespace")
    workload = hypothesis.bindings.get("workload") or hypothesis.routing.get("workload")
    if not question or not namespace or not workload or not hypothesis.target.startswith("app/"):
        return None
    return observed_creation(records, question.snapshot_id, namespace, workload, hypothesis.target)


def observed_creation(records, snapshot_id, namespace, workload, application=None):
    sources = [row for row in records.values() if row.tool == "DescribeResource" and row.status == "recorded"
               and row.snapshot_id == snapshot_id and row.arguments.get("namespace") == namespace
               and row.arguments.get("resource_type") in DEPLOYMENTS and row.arguments.get("name") == workload]
    if not sources or len({row.text for row in sources}) != 1:
        return None
    source = sources[-1]
    if (describe_field(source.text, "Name") != workload or describe_field(source.text, "Namespace") != namespace
            or not FAILED_CREATE.search(source.text)):
        return None
    desired = deployment_desired(source.text)
    replica = describe_field(source.text, "NewReplicaSet")
    match = re.fullmatch(r"([a-z0-9](?:[a-z0-9.-]*[a-z0-9])?)(?:\s+\(\d+/\d+ replicas created\))?", replica or "")
    if len(desired) != 1 or desired[0][0] <= 0 or not match or len(match[1]) > 253:
        return None
    return {"namespace": namespace, "application": application, "workload": workload, "replicaset": match[1],
            "desired_replicas": desired[0][0], "deployment_observation": source.id, "snapshot_id": source.snapshot_id}


def inspected_replica(records, binding):
    return [row for row in records.values() if row.tool == "DescribeResource" and row.snapshot_id == binding["snapshot_id"]
            and row.arguments.get("resource_type") in REPLICASETS
            and row.arguments.get("namespace") == binding["namespace"] and row.arguments.get("name") == binding["replicaset"]]


def creation_readout(records, binding):
    observed = [row for row in inspected_replica(records, binding) if row.status == "recorded"]
    if not observed or len({row.text for row in observed}) != 1:
        return None
    replica = observed[-1]
    if (describe_field(replica.text, "Name") != binding["replicaset"]
            or describe_field(replica.text, "Namespace") != binding["namespace"]
            or describe_field(replica.text, "Controlled By") != f"Deployment/{binding['workload']}"):
        return None
    rejected = [line.strip() for line in replica.text.splitlines() if re.match(r"\s*Warning\s+FailedCreate\b", line)]
    if not rejected:
        return None
    events = quota_events("\n".join(rejected))
    return {**binding, "replicaset_observation": replica.id, "failed_create": rejected, "quota_arithmetic": events,
            "scope": "captured_creation_rejection", "reported_incident_attribution": "unverified"}
