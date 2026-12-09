"""Keep an observed configuration diagnosis separate from request attribution."""

import json
from dataclasses import asdict, replace
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "具名服务发现在线预实验"
sys.path.insert(0, str(PREVIOUS))

from named_service_scope import NamedAddressASRS, lookup_targets, service_workload
from runtime.contracts import SYSTEM_VALID_SERVICES
from runtime.core import OutputParser
from scope_gate import ScopeFinding


SNAPSHOT_GOAL = "snapshot_configuration"
INCIDENT_GOAL = "reported_incident"


def scope_layers(ledger, proof):
    if proof["status"] != "supported" or proof["scope"] != "observed_running_pod_configuration":
        return None
    detail = proof["details"]
    backend = service_workload(ledger, SYSTEM_VALID_SERVICES["boutique"])
    if (backend["status"] != "declared_backend_verified" or backend.get("workload_candidate") != detail["deployment"]
            or not detail["target_service"] or detail["target_service"] == backend["service"]):
        return None
    refs = lookup_targets(ledger).get(backend["service"], set())
    callers = {e["args"].get("service_name") for e in ledger.entries if e["step"] in refs}
    if len(callers) != 1:
        return None
    caller, = callers
    if not caller or caller == detail["deployment"]:
        return None
    return {"snapshot_configuration": {"status": "verified", "candidate": detail["candidate"], "proof": detail},
            "reported_incident": {"status": "unresolved", "missing": "request_link_between_observed_edges",
                                  "observed_failure_from": caller, "observed_lookup_target": backend["service"],
                                  "failure_log_steps": sorted(refs),
                                  "observed_configuration_from": detail["deployment"],
                                  "configured_target_service": detail["target_service"]}}


def review_scope_matches(ledger, event, layers):
    incident = layers["reported_incident"]
    evidence = {x["step"] for x in event.get("evidence", ())}
    failures = set(incident["failure_log_steps"])
    if not evidence & failures:
        return False
    allowed = failures | set(layers["snapshot_configuration"]["proof"]["source_steps"])
    allowed.update(e["step"] for e in ledger.entries if e["tool"] == "GetAppYAML" and e["status"] == "observed"
                   and e["args"].get("app_name") == incident["observed_failure_from"])
    if evidence - allowed:
        return False
    if event.get("alternate_supported"):
        alternative = event["reviewed_candidate"]
        return (alternative["root_cause"] == "service_dns_resolution_failure"
                and alternative["fault_object"] == "app/" + incident["observed_failure_from"])
    return event.get("verdict") == "conflict"


class LayeredAddressASRS(NamedAddressASRS):
    def __init__(self, *args, review_model, strategy, goal=INCIDENT_GOAL):
        super().__init__(*args, review_model=review_model, strategy=strategy)
        if goal not in (SNAPSHOT_GOAL, INCIDENT_GOAL):
            raise ValueError("The caller must specify a supported diagnostic goal")
        self.goal = goal

    def address_scope(self, ledger, candidate):
        finding = super().address_scope(ledger, candidate)
        if (self.goal == INCIDENT_GOAL and finding.scope == "observed_running_pod_configuration"
                and finding.status == "supported" and finding.details.get("reported_incident_link") != "verified"):
            return ScopeFinding("unresolved", "reported_incident",
                                "The Pod configuration is verified. The reported request path still needs evidence.",
                                finding.refs, finding.details)
        return finding

    def after_action(self, state, step):
        result = super().after_action(state, step)
        if step.action_type != "submit" or step.error or not self.events:
            return result
        event = self.events[-1]
        lead = event.get("lead_candidate", {})
        if lead.get("root_cause") != "service_env_var_address_mismatch":
            return result
        local = asdict(super().address_scope(self.ledger, lead))
        layers = scope_layers(self.ledger, local)
        if layers:
            event["layered_diagnosis"] = layers
            if result.action_type == "submit" and self.goal == SNAPSHOT_GOAL:
                summary = result.action_input["key_evidence_summary"]
                if "reported request path remains unverified" not in summary:
                    summary += " The reported request path remains unverified."
                payload = result.action_input | {"key_evidence_summary": summary}
                return replace(result, action_input=payload, final_answer=json.dumps(payload, ensure_ascii=False))
        return result

    def hold(self, state, step, event, decision, reason):
        lead = event.get("lead_candidate", {})
        if decision in ("continue", "abstain") and lead.get("root_cause") == "service_env_var_address_mismatch":
            local = asdict(super().address_scope(self.ledger, lead))
            layers = scope_layers(self.ledger, local)
            if layers:
                event["layered_diagnosis"] = layers
                if (self.goal == SNAPSHOT_GOAL and not event.get("valid_checks")
                        and review_scope_matches(self.ledger, event, layers)):
                    proof = layers["snapshot_configuration"]["proof"]
                    explanation = (f"Ready Pod {proof['pod']} belongs to {proof['deployment']}. "
                                   f"Its recorded {proof['env']} is {proof['observed_container_address']}; "
                                   f"the target Service publishes TCP ports {proof['published_target_ports']}. "
                                   "The reported request path remains unverified.")
                    payload = event["draft"] | {"key_evidence_summary": explanation}
                    if OutputParser().validate_submit_payload(payload) is None:
                        self.pending = None
                        event.update(decision="accept", accepted_candidate=lead, selected_check=None,
                                     scope_finding=local, scope_resolution="verified_configuration_distinct_from_reported_edge",
                                     reason=explanation)
                        return replace(step, action_input=payload, final_answer=json.dumps(payload, ensure_ascii=False))
        return super().hold(state, step, event, decision, reason)
