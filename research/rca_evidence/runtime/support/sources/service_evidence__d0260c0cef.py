"""Render read reuse as evidence and compare declared Service addresses with observed ports."""

import re
import yaml

from harness.context import ContextBuilder


class EvidenceReferenceContext(ContextBuilder):
    @staticmethod
    def _format_step(step):
        if step.action_type == "internal" and step.action_name == "ReuseObservation":
            return f"Step {step.step_id}\nEvidence reference to Step {step.action_input['source_step']}. The earlier observation remains available."
        return ContextBuilder._format_step(step)


def service_ports(ledger):
    names = {}
    for entry, step in zip(ledger.entries, ledger.steps, strict=True):
        args = entry["args"]
        if (entry["status"] != "observed" or entry["tool"] != "GetResources"
                or args.get("resource_type") not in ("service", "services", "svc")
                or args.get("namespace") != ledger.namespace or args.get("name") or args.get("label_selector")):
            continue
        table = [re.split(r"\s{2,}", line.strip()) for line in step.observation.splitlines() if line.strip()]
        required = ["NAME", "TYPE", "CLUSTER-IP", "EXTERNAL-IP", "PORT(S)", "AGE"]
        if not table or table[0][:6] != required:
            continue
        for row in table[1:]:
            if len(row) < 6 or row[1] != "ClusterIP" or row[2] == "<none>":
                continue
            ports = row[4].split(",")
            if not all(re.fullmatch(r"\d{1,5}/TCP", port) for port in ports):
                continue
            observed = tuple(sorted({int(port.partition("/")[0]) for port in ports}))
            if all(0 < port <= 65535 for port in observed):
                names.setdefault(row[0], {}).setdefault(observed, []).append(entry["step"])
    return {name: next(iter(values.items())) for name, values in names.items() if len(values) == 1}


def declared_hints(ledger):
    ports = service_ports(ledger)
    configs = {}
    for entry, step in zip(ledger.entries, ledger.steps, strict=True):
        if entry["status"] != "observed" or entry["tool"] != "GetAppYAML":
            continue
        caller = entry["args"].get("app_name")
        try:
            docs = list(yaml.safe_load_all(step.observation))
        except yaml.YAMLError:
            continue
        matched = [d for d in docs if isinstance(d, dict) and d.get("kind") == "Deployment"
                   and isinstance(d.get("metadata"), dict) and d["metadata"].get("name") == caller
                   and d["metadata"].get("namespace") == ledger.namespace]
        if len(matched) != 1:
            continue
        spec = matched[0].get("spec")
        template = spec.get("template") if isinstance(spec, dict) else None
        pod_spec = template.get("spec") if isinstance(template, dict) else None
        containers = pod_spec.get("containers") if isinstance(pod_spec, dict) else None
        if not isinstance(containers, list):
            continue
        for container in containers:
            env = container.get("env") if isinstance(container, dict) else None
            if not isinstance(env, list):
                continue
            for var in env:
                if not isinstance(var, dict):
                    continue
                name, address = var.get("name"), var.get("value")
                if isinstance(name, str) and name.endswith(("_ADDR", "_ADDRESS")):
                    value = address if isinstance(address, str) and "valueFrom" not in var else None
                    key = caller, container.get("name"), name
                    configs.setdefault(key, {}).setdefault(value, []).append(entry["step"])
    hints = []
    for (caller, container, name), values in configs.items():
        if len(values) != 1:
            continue
        value, config_steps = next(iter(values.items()))
        address = re.fullmatch(r"([a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*):(\d{1,5})", value or "")
        if not address:
            continue
        host, port = address[1], int(address[2])
        target, _, domain = host.partition(".")
        if (domain not in ("", ledger.namespace, ledger.namespace + ".svc", ledger.namespace + ".svc.cluster.local")
                or target not in ports or not 0 < port <= 65535):
            continue
        service_values, service_steps = ports[target]
        if port not in service_values:
            hints.append({"candidate": {"fault_object": "app/" + caller, "root_cause": "service_env_var_address_mismatch"},
                          "deployment": caller, "container": container, "env": name, "declared_address": value,
                          "target_service": target, "observed_service_tcp_ports": list(service_values),
                          "configuration_steps": config_steps, "service_inventory_steps": service_steps,
                          "scope": "declared_configuration_in_snapshot", "runtime_use": "unverified",
                          "reported_incident_link": "unverified"})
    return hints
