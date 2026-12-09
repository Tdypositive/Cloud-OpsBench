"""Extend component verification with bound, structured provider runtime observations."""

from dataclasses import replace
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1组件可用性核验"))

import component_availability as component
from quota_scope import observations


RUNTIME_TOOL = "GetComponentProviderRuntime"


def runtime_finding(ledger, rule, finding):
    """Complete the existing scope gate using states emitted by an independent runtime reader."""
    facts = finding.details
    providers = facts.get("providers")
    if not providers:
        return finding
    states = {node: {} for node in providers}
    for record in observations(ledger).values():
        node = record.arguments.get("node")
        if record.tool != RUNTIME_TOOL or node not in states or record.arguments.get("component") != rule.component:
            continue
        try:
            value = json.loads(record.text)
        except (ValueError, TypeError):
            continue
        if (not isinstance(value, dict) or value.get("node") != node or value.get("component") != rule.component
                or value.get("state") not in ("stopped", "running") or not value.get("source_receipt")):
            continue
        states[node].setdefault(value["state"], []).append(record.id)
    if not any(states.values()):
        return finding
    refs = {node: [ref for group in evidence.values() for ref in group] for node, evidence in states.items()}
    bound = {node: "conflicting" if len(values) > 1 else next(iter(values), "unknown") for node, values in states.items()}
    details = facts | {"bound_runtime_states": bound, "runtime_state_refs": refs}
    node = facts["node"]
    prior_state, runtime_state = facts["instance_status"], bound.get(node, "unknown")
    if runtime_state != "unknown":
        details["instance_status"] = runtime_state
    details["instance_refs"] = [*facts["instance_refs"], *refs.get(node, [])]
    linked_refs = tuple(dict.fromkeys((*finding.refs, *(ref for group in refs.values() for ref in group))))
    serving_conflict = any(serving is True and bound[name] == "stopped" for name, serving in providers.items())
    if (serving_conflict or "conflicting" in bound.values()
            or (prior_state != "unknown" and prior_state != details["instance_status"])):
        details["function_status"] = "unknown"
        return replace(finding, status="competing", reason="Observed provider runtime states disagree.", refs=linked_refs, details=details)
    if (finding.status == "unresolved" and facts.get("missing") == ["unverified_provider_availability"]
            and facts.get("provider_roster_complete") is True and all(state == "stopped" for state in bound.values())):
        details.update(function_status="unavailable", missing=[])
        return replace(finding, status="supported", reason="All providers in the complete applicable roster are observed stopped.",
                       refs=linked_refs, details=details)
    return replace(finding, refs=linked_refs, details=details)


class RuntimeComponentASRS(component.ComponentASRS):
    def __init__(self, *args, component_rules, **kwargs):
        super().__init__(*args, component_rules=component_rules, **kwargs)
        original = self.base_scope

        def check(ledger, candidate):
            finding = original(ledger, candidate)
            rule = component_rules.get(candidate["root_cause"])
            return runtime_finding(ledger, rule, finding) if rule else finding

        self.base_scope = check
