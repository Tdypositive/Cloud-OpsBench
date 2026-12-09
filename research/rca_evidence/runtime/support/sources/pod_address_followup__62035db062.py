"""Route a declared address mismatch to runtime Pod and owner evidence."""

import re

from advisor import resource_type
from run_pilot import field, label_map


def application_pods(ledger, app):
    observed = []
    for entry, step in zip(ledger.entries, ledger.steps, strict=True):
        args = entry["args"]
        if (entry["tool"] != "GetResources" or entry["status"] != "observed"
                or resource_type(args) != "pods" or args.get("namespace") != ledger.namespace
                or not args.get("show_labels") or args.get("name") or args.get("label_selector")):
            continue
        table = [line.split() for line in step.observation.splitlines() if line.strip()]
        if not table or table[0][:3] != ["NAME", "READY", "STATUS"] or table[0][-1] != "LABELS":
            continue
        names = [row[0] for row in table[1:]]
        candidates = []
        if len(names) != len(set(names)) or any(len(row) < len(table[0]) for row in table[1:]):
            continue
        for row in table[1:]:
            ready = re.fullmatch(r"([1-9]\d*)/(\d+)", row[1])
            labels = label_map(row[-1])
            if ready and ready[1] == ready[2] and row[2] == "Running" and labels and labels.get("app") == app:
                candidates.append(row[0])
        observed.append((entry["step"], tuple(sorted(candidates))))
    if observed and len({names for _, names in observed}) == 1:
        return observed[-1]
    return None


def environment(raw, container, variable):
    sections = re.search(r"(?m)^Containers:[ \t]*\r?\n((?:[ \t]+[^\r\n]*\r?\n)+)", raw)
    if not sections:
        return None
    containers = re.split(r"(?m)^  (\S[^:\r\n]*):[ \t]*\r?\n", sections[1])
    blocks = [body for name, body in zip(containers[1::2], containers[2::2], strict=True) if name == container]
    if len(blocks) != 1:
        return None
    block = blocks[0]
    if not re.search(r"(?m)^    State:[ \t]*Running[ \t]*\r?$", block) or not re.search(
            r"(?m)^    Ready:[ \t]*True[ \t]*\r?$", block):
        return None
    env = re.search(r"(?m)^    Environment:[ \t]*\r?\n((?:      [^\r\n]+\r?\n)+)", block)
    values = re.findall(rf"(?m)^      {re.escape(variable)}:[ \t]*(\S+)[ \t]*\r?$", env[1]) if env else ()
    return values[0] if len(values) == 1 else None


def route(ledger, hint):
    """Return the next evidence action or a bounded finding from the current ledger."""
    app = hint["deployment"]
    namespace = ledger.namespace
    base = {"candidate": hint["candidate"], "target_service": hint["target_service"],
            "declared_address": hint["declared_address"], "reported_incident_link": "unverified",
            "process_use": "unverified"}

    def next_check(stage, tool, arguments, basis, supports, challenges):
        return base | {"status": stage, "next_check": {"tool": tool, "arguments": arguments, "basis": basis,
                                                        "supports": supports, "challenges": challenges}}

    inventory = application_pods(ledger, app)
    if inventory is None:
        return next_check("need_pod_binding", "GetResources",
                          {"resource_type": "pods", "namespace": namespace, "show_labels": True},
                          hint["configuration_steps"][-1], "One Ready Pod has the source application's observed label.",
                          "The source application has no unique Ready Pod with an observed matching label.")
    pod_inventory_ref, pods = inventory
    if len(pods) != 1:
        return base | {"status": "unresolved_pod_binding", "ready_pods": list(pods), "source_steps": [pod_inventory_ref]}
    pod, = pods
    pod_ref, fact = ledger.latest("pod", name=pod)
    if fact is None:
        return next_check("need_container_environment", "DescribeResource",
                          {"resource_type": "pod", "namespace": namespace, "name": pod}, pod_inventory_ref,
                          "The bound Ready container's observed environment matches the mismatched declared address.",
                          "Its observed environment differs from the declaration or the field is not recorded.")
    raw = ledger.raw(pod_ref)
    if (fact["status"] != "Running" or (fact["labels"] or {}).get("app") != app
            or len({ledger.raw(ref) for ref, value in ledger.facts("pod") if value["name"] == pod}) != 1):
        return base | {"status": "unresolved_pod_identity", "pod": pod, "source_steps": [pod_inventory_ref, pod_ref]}
    address = environment(raw, hint["container"], hint["env"])
    local = base | {"pod": pod, "container": hint["container"], "env": hint["env"],
                    "observed_container_address": address, "source_steps": [pod_inventory_ref, pod_ref]}
    if address is None:
        return local | {"status": "container_variable_unobserved"}
    if address != hint["declared_address"]:
        return local | {"status": "container_configuration_differs_from_template"}
    owner = re.fullmatch(r"ReplicaSet/([a-z0-9][a-z0-9.-]*)", field(raw, "Controlled By"))
    if not owner:
        return local | {"status": "unresolved_workload_owner"}
    reference, replica = ledger.latest("replicasets", name=owner[1])
    if not replica:
        return next_check("need_controller_owner", "DescribeResource",
                          {"resource_type": "replicaset", "namespace": namespace, "name": owner[1]}, pod_ref,
                          "The observed ReplicaSet is controlled by the deployment associated with the address.",
                          "The ReplicaSet owner differs or its ownership cannot be observed.") | {
                                  "pod": pod, "observed_container_address": address}
    if (replica["owner"] != f"Deployment/{app}"
            or len({ledger.raw(ref) for ref, value in ledger.facts("replicasets") if value["name"] == owner[1]}) != 1):
        return local | {"status": "unresolved_workload_owner", "replicaset_observation": reference}
    return local | {"status": "verified_running_pod_configuration", "scope": "observed_running_pod_configuration",
                    "deployment": app, "replicaset": owner[1], "published_target_ports": hint["observed_service_tcp_ports"],
                    "source_steps": sorted({*hint["configuration_steps"], *hint["service_inventory_steps"],
                                            pod_inventory_ref, pod_ref, reference})}
