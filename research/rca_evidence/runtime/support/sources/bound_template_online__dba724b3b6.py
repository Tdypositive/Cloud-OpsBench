"""Find missing workload declarations without depending on a model-selected read."""

from dataclasses import asdict
from pathlib import Path
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
QUOTA = HERE.parent / "v3.1资源配额在线验收"
sys.path.insert(0, str(QUOTA))

import runtime_kernel as kernel
from creation_failure import describe_field
from evidence_ledger import deployment_manifest
from named_template_audit import missing_template
from observed_request import observed_failed_calls
from quota_by_dimension import VERIFIERS, quota_by_dimension
from quota_online import ObservedQuotaASRS, QuotaContext
from quota_scope import observations
from run_pilot import label_map, named


PRECURSOR_TOOLS = {"GetErrorLogs", "GetRecentLogs", "GetResources", "DescribeResource"}


def refused_service(ledger):
    inputs = observations(ledger)
    inputs["question"] = SimpleNamespace(id="question", tool="Incident", status="recorded", arguments={},
                                         snapshot_id="single_observed_snapshot")
    calls = observed_failed_calls(inputs, ledger.namespace)
    named_services = {item["service"] for item in calls}
    if len(named_services) != 1:
        return None
    service, = named_services
    refs = sorted({ref for call in calls for ref in call["service_observations"]})
    return service, refs


def next_discovery(ledger):
    target = refused_service(ledger)
    if not target:
        return None
    service, refs = target
    observed = [r for r in observations(ledger).values() if r.tool == "DescribeResource"
                and r.arguments.get("resource_type") in ("service", "services", "svc")
                and r.arguments.get("name") == service and r.arguments.get("namespace") == ledger.namespace]
    if not observed:
        return {"stage": "need_service", "service": service,
                "check": {"tool": "DescribeResource", "arguments": {"resource_type": "service", "name": service,
                         "namespace": ledger.namespace}, "basis": refs[-1],
                         "supports": "The bound Service exposes an applicable selector.",
                         "challenges": "The Service target or its applicable selector cannot be verified."}}
    reply = observed[-1]
    endpoints = describe_field(reply.text, "Endpoints")
    if (len({r.text for r in observed}) != 1 or not named(reply.text, ledger.namespace, service)
            or endpoints not in (None, "", "<none>")):
        return None
    missing = missing_template(ledger)
    return {"stage": "need_template", **missing} if missing else None


class BoundTemplateASRS(ObservedQuotaASRS):
    def __init__(self, *args, settings, review_model, controller_route, template_route):
        super().__init__(*args, settings=settings, review_model=review_model, controller_route=controller_route)
        self.template_route = template_route and settings.acquisition != "native"
        self.template_attempts = set()

    def discover_template(self, trigger):
        event = {"trigger_step": trigger, "route_kind": "refused_service_template"}
        for _ in range(2):
            upcoming = next_discovery(self.ledger)
            if not upcoming:
                break
            stage, step = upcoming["stage"], upcoming["check"]
            signature = kernel.core.action_key(step["tool"], step["arguments"])
            if signature in self.template_attempts:
                break
            self.template_attempts.add(signature)
            if self.agent.remaining < 2 or self.tools.remaining < (2 if stage == "need_service" else 1):
                event["blocked"] = "shared_budget"
                break
            if not self.follow_check({stage: step}, "Bind the refused Service to its declared workload.", event):
                event["blocked"] = "seen_or_unbound_action"
                break
            if stage != "need_template":
                continue
            receipt = event["unified_followups"][-1]
            app = step["arguments"]["app_name"]
            spec = deployment_manifest(receipt["observation"] or "", self.ledger.namespace, app)
            template = spec.get("template") if spec else None
            meta = template.get("metadata") if isinstance(template, dict) else None
            labels = meta.get("labels") if isinstance(meta, dict) else None
            if not isinstance(labels, dict) or not all(labels.get(k) == v for k, v in upcoming["selector"].items()):
                event["status"] = "template_binding_unresolved"
                break
            event["status"] = "declared_backend_verified"
            self.update_address(trigger)
            if self.controller_route:
                self.observe_controller(trigger)
            self.refresh_quota_notice(trigger)
            break
        if "unified_followups" in event or "blocked" in event:
            self.discoveries.append(event)

    def refresh_quota_notice(self, trigger):
        found = []
        for kind in VERIFIERS:
            candidate = {"fault_object": f"namespace/{self.ledger.namespace}", "root_cause": kind}
            proof = quota_by_dimension(self.ledger, candidate)
            if proof.status == "supported":
                found.append({"candidate": candidate, "finding": asdict(proof)})
        new = found[0] if len(found) == 1 else None
        self.controller_evidence = new
        if new and not any(row["candidate"] == new["candidate"] and row["source_steps"] == new["finding"]["refs"]
                           for row in self.quota_notices):
            self.quota_notices.append({"step": trigger, "candidate": new["candidate"],
                                       "source_steps": new["finding"]["refs"], "scope": new["finding"]["scope"]})

    def after_action(self, state, step):
        result = super().after_action(state, step)
        if (self.template_route and step.action_type == result.action_type == "tool"
                and step.action_name in PRECURSOR_TOOLS and not result.error and not state.finished):
            self.discover_template(step.step_id)
        return result
