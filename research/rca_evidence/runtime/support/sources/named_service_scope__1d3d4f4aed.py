"""Bind a failed lookup to an observed Service and inspect its declared workload."""

import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "地址补查在线接入预实验"
sys.path.insert(0, str(PREVIOUS))

import address_online as address
from evidence_ledger import deployment_manifest
from run_pilot import field, label_map, named
from runtime.contracts import SYSTEM_VALID_SERVICES
from service_evidence import service_ports


DNS_FAILURE = re.compile(r"\bdial tcp: lookup ([a-z0-9.-]+) on [^\s]+:\s+no such host\b", re.I)
ENTRY_TOOLS = {"GetErrorLogs", "GetResources", "DescribeResource", "GetAppYAML"}


def lookup_targets(ledger):
    refs = {}
    domains = {"", ledger.namespace, ledger.namespace + ".svc", ledger.namespace + ".svc.cluster.local"}
    for entry, step in zip(ledger.entries, ledger.steps, strict=True):
        if (entry["tool"] != "GetErrorLogs" or entry["status"] != "observed"
                or entry["args"].get("namespace") != ledger.namespace):
            continue
        try:
            body = json.loads(step.observation)
        except (TypeError, ValueError):
            continue
        patterns = body.get("patterns") if isinstance(body, dict) else None
        if not isinstance(patterns, list):
            continue
        for item in patterns:
            sample = item.get("sample") if isinstance(item, dict) else None
            if not isinstance(sample, str):
                continue
            try:
                event = json.loads(sample)
            except ValueError:
                continue
            error = event.get("error") if isinstance(event, dict) else None
            if not isinstance(error, str):
                continue
            for match in DNS_FAILURE.finditer(error):
                host, _, domain = match[1].casefold().rstrip(".").partition(".")
                if domain in domains and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", host):
                    refs.setdefault(host, set()).add(entry["step"])
    return refs


def service_workload(ledger, valid_apps):
    targets = lookup_targets(ledger)
    anchored = service_ports(ledger)
    observed_targets = sorted(set(targets) & set(anchored))
    if len(observed_targets) != 1:
        return {"status": "no_unique_observed_service", "observed_targets": observed_targets}
    service, = observed_targets
    ns = ledger.namespace
    descriptions = [(e["step"], step.observation) for e, step in zip(ledger.entries, ledger.steps, strict=True)
                    if e["status"] == "observed" and e["tool"] == "DescribeResource"
                    and e["args"].get("resource_type") in ("service", "services", "svc")
                    and e["args"].get("namespace") == ns and e["args"].get("name") == service]
    base = {"service": service, "source_steps": sorted(targets[service] | set(anchored[service][1])),
            "reported_request_link": "unverified"}
    if not descriptions:
        return base | {"status": "need_named_service_description",
                       "check": {"tool": "DescribeResource", "arguments": {"resource_type": "service",
                                 "name": service, "namespace": ns}, "basis": anchored[service][1][-1],
                                 "supports": "A named Service exposes a selector that identifies a workload candidate.",
                                 "challenges": "The Service has no applicable or observed selector."}}
    ref, raw = descriptions[-1]
    if len({text for _, text in descriptions}) != 1 or not named(raw, ns, service):
        return base | {"status": "service_identity_unresolved"}
    selector = label_map(field(raw, "Selector"))
    app = (selector or {}).get("app")
    if not app or app not in valid_apps:
        return base | {"status": "no_registered_workload_candidate"}
    base |= {"workload_candidate": app, "selector": selector, "source_steps": sorted(set(base["source_steps"]) | {ref})}
    records = [(e["step"], step.observation) for e, step in zip(ledger.entries, ledger.steps, strict=True)
               if e["status"] == "observed" and e["tool"] == "GetAppYAML" and e["args"].get("app_name") == app]
    if not records:
        return base | {"status": "need_named_workload_configuration",
                       "check": {"tool": "GetAppYAML", "arguments": {"app_name": app}, "basis": ref,
                                 "supports": "A same-namespace Deployment template matches the Service's observed selector.",
                                 "challenges": "The named template or the Service's intended backend relationship cannot be verified."}}
    config_ref, output = records[-1]
    spec = deployment_manifest(output, ns, app)
    template = spec.get("template") if spec else None
    metadata = template.get("metadata") if isinstance(template, dict) else None
    labels = metadata.get("labels") if isinstance(metadata, dict) else None
    if (len({raw for _, raw in records}) != 1 or not isinstance(labels, dict)
            or any(labels.get(k) != v for k, v in selector.items())):
        return base | {"status": "declared_backend_unresolved"}
    return base | {"status": "declared_backend_verified", "source_steps": sorted(set(base["source_steps"]) | {config_ref})}


class NamedAddressASRS(address.AddressASRS):
    def __init__(self, *args, review_model, strategy):
        super().__init__(*args, review_model=review_model, strategy=strategy)
        self.discoveries = []
        self.discovery_marks = set()

    def discover_workload(self, trigger):
        event = {"trigger_step": trigger}
        state = service_workload(self.ledger, SYSTEM_VALID_SERVICES["boutique"])
        if not state.get("check"):
            return
        key = (state.get("service"), state["status"])
        if key in self.discovery_marks:
            return
        self.discovery_marks.add(key)
        while check := state.get("check"):
            minimum = 5 if state["status"] == "need_named_service_description" else 4
            if self.tool_limit - self.tools.calls < minimum or self.agent.remaining < 2:
                event["blocked"] = "shared_budget"
                break
            if not self.follow_check({state["status"]: check}, state["status"], event):
                event["blocked"] = "inadmissible_or_seen"
                break
            state = service_workload(self.ledger, SYSTEM_VALID_SERVICES["boutique"])
        event["result"] = state
        self.discoveries.append(event)
        if state["status"] == "declared_backend_verified":
            self.update_address(trigger)

    def after_action(self, state, step):
        result = super().after_action(state, step)
        if (step.action_type == result.action_type == "tool" and step.action_name in ENTRY_TOOLS
                and not result.error and not state.finished):
            self.discover_workload(step.step_id)
        return result
