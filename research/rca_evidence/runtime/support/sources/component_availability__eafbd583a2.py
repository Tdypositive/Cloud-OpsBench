"""Evaluate an observed instance separately from the function served by its eligible providers."""

from dataclasses import dataclass, replace
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
R6 = HERE.parent / "v3.1工作负载清单在线验收"
sys.path.insert(0, str(R6))

from workload_inventory_online import WorkloadInventoryASRS, kernel
from quota_scope import observations
from scope_gate import ScopeFinding


POLICY = HERE / "component_policy.json"
KNOWLEDGE = HERE.parents[1] / "GitHub研究分支预实验/working_source/research/rca_evidence/evidence_rules.json"
FUNCTION_SCOPE = "observed_component_function_availability"
NAME = re.compile(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


@dataclass(frozen=True)
class ComponentRule:
    component: str
    function: str
    source_support: str
    source_refute: str
    source_attribution: str


def load_rules():
    rules = {kind: ComponentRule(**entry) for kind, entry in json.loads(POLICY.read_text(encoding="utf-8"))["rules"].items()}
    catalog = {row["id"]: row for row in json.loads(KNOWLEDGE.read_text(encoding="utf-8"))["rules"]}
    for kind, rule in rules.items():
        source = catalog[kind]
        if (source["target"] != "node"
                or not any(row["id"] == rule.source_support and "node_component" in row["requires"] for row in source["support"])
                or not any(row["id"] == rule.source_refute and "node_component" in row["requires"] for row in source["refute"])
                or not any(row["id"] == rule.source_attribution and "event_link" in row["requires"] for row in source["attribution"])):
            raise ValueError(f"Component rule references no applicable local evidence specification: {kind}")
    return rules


def service_state(record):
    """Bind the response header and systemd unit to the exact tool parameters."""
    node = record.arguments.get("node_name")
    component = record.arguments.get("service_name")
    if not node or not component:
        return None
    if (re.findall(r"^Service:[ \t]*(\S+)[ \t]*\r?$", record.text, re.M) != [component]
            or re.findall(r"^Node:[ \t]*(\S+)[ \t]*\r?$", record.text, re.M) != [node]):
        return None
    units = re.findall(r"^Status:[ \t]*(?:[●○×][ \t]+)?(\S+\.service)(?=\s|$)", record.text, re.M)
    active = re.findall(r"^[ \t]+Active:[ \t]*([^\r\n]+)", record.text, re.M)
    if units != [f"{component}.service"] or len(active) != 1:
        return None
    status = active[0].strip()
    if re.match(r"active \(running\)(?:\s|$)", status):
        return "running"
    if re.match(r"(?:inactive \(dead\)(?:\s|$)|failed(?:\s|$))", status):
        return "stopped"
    return None


def function_roster(record, rule):
    """Read an explicit provider census and serving observations if the tool supplies them."""
    try:
        data = json.loads(record.text)
    except (ValueError, TypeError):
        return None
    rows = data.get("component_topology") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return None
    matching = [row for row in rows if isinstance(row, dict) and row.get("component") == rule.component
                and row.get("function") == rule.function]
    if len(matching) != 1:
        return None
    row, = matching
    providers, complete = row.get("providers"), row.get("complete")
    if type(complete) is not bool or not isinstance(providers, list) or not providers:
        return None
    serving = {}
    for provider in providers:
        if not isinstance(provider, dict):
            return None
        node, observed_serving = provider.get("node"), provider.get("serving")
        if (not isinstance(node, str) or not NAME.fullmatch(node) or node in serving
                or (observed_serving is not None and type(observed_serving) is not bool)):
            return None
        serving[node] = observed_serving
    return complete, serving


def component_scope(ledger, candidate, rule):
    target = candidate["fault_object"]
    node = target.removeprefix("node/")
    details = {"component": rule.component, "function": rule.function, "node": node, "instance_status": "unknown",
               "function_status": "unknown", "incident_link": "unverified",
               "rule_sources": [rule.source_support, rule.source_refute, rule.source_attribution]}

    def find(status, reason, refs=()):
        return ScopeFinding(status, FUNCTION_SCOPE, reason, tuple(dict.fromkeys(refs)), details)

    if target == node or not NAME.fullmatch(node):
        return find("unresolved", "The candidate needs a named node.")

    reads, rosters = {}, []
    for ref, record in observations(ledger).items():
        if record.tool == "CheckNodeServiceStatus" and record.arguments.get("service_name") == rule.component:
            if state := service_state(record):
                reads.setdefault(record.arguments["node_name"], {}).setdefault(state, []).append(ref)
        elif record.tool == "GetClusterConfiguration" and not record.arguments:
            if roster := function_roster(record, rule):
                rosters.append((ref, roster))

    current = reads.get(node, {})
    local_refs = [ref for refs in current.values() for ref in refs]
    details["instance_refs"] = local_refs
    if len(current) > 1:
        details["instance_status"] = "conflicting"
        return find("competing", "Recorded states of the named instance disagree.", local_refs)
    details["instance_status"] = next(iter(current), "unknown")

    if not rosters:
        details["missing"] = ["applicable_provider_roster"]
        return find("unresolved", "The serving scope has no recorded provider roster.", local_refs)
    topology_refs = [ref for ref, _ in rosters]
    complete, providers = rosters[0][1]
    refs = local_refs + topology_refs
    if any(roster != rosters[0][1] for _, roster in rosters):
        return find("competing", "Recorded provider rosters disagree.", refs)
    details.update(provider_roster_complete=complete, providers=providers)
    if node not in providers:
        details["missing"] = ["candidate_provider_binding"]
        return find("unresolved", "The named instance is not bound to the applicable function.", refs)

    provider_refs = [ref for name in providers for state in reads.get(name, {}).values() for ref in state]
    refs.extend(provider_refs)
    if any(len(reads.get(name, {})) > 1 or (serving is True and "stopped" in reads.get(name, {}))
           for name, serving in providers.items()):
        return find("competing", "Instance and functional observations disagree for an applicable provider.", refs)
    serving_nodes = [name for name, serving in providers.items() if serving is True]
    if serving_nodes:
        details.update(function_status="serving", serving_nodes=serving_nodes)
        return find("refuted", "An applicable provider is observed serving the function.", refs)
    if complete and all("stopped" in reads.get(name, {}) for name in providers):
        details["function_status"] = "unavailable"
        return find("supported", "All providers in the complete applicable roster are observed stopped.", refs)
    details["missing"] = (["complete_provider_roster"] if not complete else ["unverified_provider_availability"])
    return find("unresolved", "The observations do not establish that every applicable provider is unavailable.", refs)


class ComponentASRS(WorkloadInventoryASRS):
    def __init__(self, *args, component_rules, **kwargs):
        super().__init__(*args, **kwargs)
        previous = self.base_scope

        def scope(ledger, candidate):
            rule = component_rules.get(candidate["root_cause"])
            return component_scope(ledger, candidate, rule) if rule else previous(ledger, candidate)

        self.base_scope = scope

    def grounded_submit(self, step, event, scope):
        if scope.scope != FUNCTION_SCOPE:
            return super().grounded_submit(step, event, scope)
        fact = scope.details
        nodes = ", ".join(sorted(fact["providers"]))
        summary = (f"{fact['component']} is recorded stopped on {fact['node']}. The complete applicable provider roster "
                   f"for {fact['function']} contains {nodes}, and all recorded providers are stopped. "
                   "Attribution to a specific reported failure remains unverified.")
        payload = step.action_input | {"key_evidence_summary": summary}
        kernel.require(kernel.core.OutputParser().validate_submit_payload(payload) is None, "Invalid grounded component summary")
        event["submitted_evidence_summary"] = summary
        return replace(step, action_input=payload, final_answer=json.dumps(payload, ensure_ascii=False))
