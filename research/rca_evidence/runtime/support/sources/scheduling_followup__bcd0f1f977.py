"""Investigate a held scheduling draft using the numbered Agent's shared budget."""

from dataclasses import replace
import re

from claim_review import select_check
from numbered_integration import NumberedReviewHooks
from run_pilot import field, label_map
from run_v210 import DEFAULT_TOOL_LIMIT
from runtime.core import StepRecord
from scope_gate import CORDON, MEMORY, TAINT, assess_scope, displayed_values, memory_bytes, memory_request_lower_bound
from selection import Action, Branch, Question, select
from selector_joint_policy import SELECTOR, selector_finding


NODE_TOOL = "DescribeResource"
NODE_TYPES = {"node", "nodes", "no"}
SNAPSHOT_SCOPE = "captured_placement_under_observed_requirements"


def node_balance(raw, node, selector):
    raw = raw.replace("\r\n", "\n")
    if field(raw, "Name") != node["name"] or field(raw, "Unschedulable") != "false":
        return None
    taints = displayed_values(raw, "Taints")
    if taints is None or sorted(taints) != sorted(node["taints"]):
        return None
    if selector:
        labels = displayed_values(raw, "Labels")
        parsed = label_map(",".join(labels)) if labels else None
        if parsed is None or any(parsed.get(k) != v for k, v in selector.items()):
            return None
    values = displayed_values(raw, "Allocatable") or []
    capacities = [value.split(":", 1)[1].strip() for value in values if value.startswith("memory:")]
    allocated = re.search(r"(?ms)^Allocated resources:[ \t]*\n(.*?)(?=^[A-Za-z].*?:|\Z)", raw)
    requests = re.findall(r"(?m)^[ \t]+memory[ \t]+(\S+)[ \t]+\(", allocated[1]) if allocated else []
    if len(capacities) != 1 or len(requests) != 1:
        return None
    allocatable, allocated = memory_bytes(capacities[0]), memory_bytes(requests[0])
    resources = node.get("allocatable_resources")
    listed = memory_bytes(resources.get("memory")) if isinstance(resources, dict) else None
    if allocatable is None or allocated is None or allocatable != listed:
        return None
    return allocatable - allocated


def scope_with_followups(ledger, candidate):
    mechanism = candidate["root_cause"]
    if mechanism == SELECTOR:
        return selector_finding(ledger, candidate)
    prior = assess_scope(ledger, candidate)
    if mechanism == TAINT and prior.status == "unresolved" and candidate["fault_object"].startswith("app/"):
        alternate = selector_finding(ledger, candidate)
        if alternate.status == "supported":
            return replace(prior, status="competing", refs=alternate.refs,
                           reason="The observed selector already excludes all nodes. The taint is not established as the sole blocker.",
                           details=alternate.details | {"alternative": SELECTOR, "event_time": "unverified"})
    if mechanism != MEMORY or prior.status != "unresolved" or "blocked_nodes" not in prior.details:
        return prior

    pod_ref, inventory_ref = prior.refs
    _, pod = ledger.latest("pod", name=prior.details["pod"])
    _, cluster = ledger.latest("cluster")
    nodes = {node["name"]: node for node in cluster["nodes"]}
    event = ", ".join(pod["scheduler_events"][-1]["restrictions"]).casefold()
    memory_count = re.findall(r"\b(\d+)\s+insufficient memory\b", event)
    cordon_count = re.findall(r"\b(\d+)\s+node\(s\) were unschedulable\b", event)
    recognized = re.sub(r"\d+\s+(?:insufficient memory|node\(s\) were unschedulable)", "", event)
    details = prior.details
    cordoned = set(details["blocked_nodes"][CORDON])
    eligible = set(details["nodes"]) - cordoned
    if (not eligible or recognized.strip(" ,.") or len(memory_count) != 1 or int(memory_count[0]) != len(eligible)
            or cordon_count != ([str(len(cordoned))] if cordoned else [])
            or details["blocked_nodes"][TAINT] or len({ledger.raw(ref) for ref, _ in ledger.facts("cluster")}) != 1):
        return prior
    request = memory_request_lower_bound(ledger.raw(pod_ref))
    if request is None:
        return prior

    observations = {name: [] for name in eligible}
    attempted = set()
    selector = details["selector"]
    for entry, step in zip(ledger.entries, ledger.steps, strict=True):
        args = entry["args"]
        name = args.get("name")
        if (entry["tool"] != NODE_TOOL or args.get("resource_type") not in NODE_TYPES or name not in eligible
                or args.get("namespace") not in (None, "", ledger.namespace)):
            continue
        attempted.add(name)
        if entry["status"] == "observed":
            observations[name].append((entry["step"], node_balance(step.observation, nodes[name], selector)))
    verified = {name: rows[0] for name, rows in observations.items() if rows and rows[0][1] is not None
                and all(balance == rows[0][1] for _, balance in rows)}
    missing = sorted(eligible - verified.keys())
    not_excluded = sorted(name for name, (_, balance) in verified.items() if balance >= request)
    facts = details | {"eligible_nodes_for_memory": sorted(eligible), "request_lower_bound_bytes": str(request),
                       "remaining_bytes": {name: str(balance) for name, (_, balance) in sorted(verified.items())},
                       "unverified_nodes": missing, "not_excluded_by_lower_bound": not_excluded,
                       "event_time": "unverified"}
    refs = (pod_ref, inventory_ref, *(ref for ref, _ in verified.values()))
    if not missing and not not_excluded:
        return replace(prior, status="supported", scope=SNAPSHOT_SCOPE, refs=refs, details=facts,
                       reason="Every eligible node's recorded memory request balance falls below the pending Pod's observed request lower bound.")
    if not not_excluded and not (attempted & set(missing)):
        facts.update(next_node_candidates=missing, node_inventory_ref=inventory_ref)
    return replace(prior, refs=refs, details=facts)


class SchedulingFollowupHooks(NumberedReviewHooks):
    def __init__(self, *args, review_model=None, tool_limit=DEFAULT_TOOL_LIMIT):
        super().__init__(*args, review_model=review_model, scope_assessor=scope_with_followups)
        self.tool_limit = min(tool_limit, DEFAULT_TOOL_LIMIT)

    def request_review(self, state, packet, event, repair=None):
        review, raw = super().request_review(state, packet, event, repair)
        if review and review["verdict"] == "supported" and review["candidate_id"] == packet.lead:
            self.follow_placement(packet.candidates[packet.lead], event)
        return review, raw

    def follow_placement(self, candidate, event):
        while True:
            finding = self.scope_assessor(self.ledger, candidate)
            nodes = finding.details.get("next_node_candidates")
            remaining = self.tool_limit - self.tools.calls
            if not nodes or len(nodes) > remaining:
                return
            checks = [{"tool": NODE_TOOL, "arguments": {"resource_type": "nodes", "name": node,
                                                         "namespace": self.ledger.namespace},
                       "basis": finding.details["node_inventory_ref"],
                       "supports": "The node's recorded memory request balance is below the Pod's request lower bound.",
                       "challenges": "This query does not exclude the node under the observed request lower bound."} for node in nodes]
            _, available = select_check(checks, self.ledger, self.registry)
            if len(available) != len(nodes):
                return
            slots = frozenset(nodes)
            question = Question("Do the remaining nodes lack sufficient memory request balance?",
                                (Branch("supports", slots, "All eligible nodes have a verified memory shortfall."),))
            options = [Action(row["arguments"]["name"], frozenset({row["arguments"]["name"]})) for row in available]
            selection = select(question, set(), options, set(), remaining, "cdea")
            chosen = next((row for row in available if row["arguments"]["name"] == selection["selected"]), None)
            if chosen is None:
                return
            response = self.tools.execute(chosen["tool"], chosen["arguments"])
            # Supplemental evidence has its own IDs and does not advance the native model round.
            ref = min((0, *(entry["step"] for entry in self.ledger.entries))) - 1
            observation = StepRecord(ref, "", "", action_type="tool", action_name=chosen["tool"],
                                     action_input=chosen["arguments"], observation=response.get("observation"),
                                     error=response.get("error"), tool_latency=response.get("latency"))
            self.ledger.append(observation)
            event.setdefault("placement_followups", []).append(
                {"selection": selection, "check": chosen, "evidence": self.ledger.entries[-1],
                 "observation": observation.observation})
