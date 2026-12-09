"""Complete the missing inventory prerequisite before verifying memory placement."""

from claim_review import select_check
from runtime.core import StepRecord
from scheduling_followup import SchedulingFollowupHooks
from scope_gate import MEMORY, memory_request_lower_bound
from selection import Action, Branch, Question, select


INVENTORY_TOOL = "GetClusterConfiguration"


class InventoryFollowupHooks(SchedulingFollowupHooks):
    def follow_placement(self, candidate, event):
        finding = self.scope_assessor(self.ledger, candidate)
        remaining = self.tool_limit - self.tools.calls
        needs_inventory = finding.status == "unresolved" and finding.details.get("suggested_tool") == INVENTORY_TOOL
        if candidate["root_cause"] == MEMORY and needs_inventory and remaining > 0:
            pod_ref, = finding.refs
            pod = next(value for ref, value in self.ledger.facts("pod") if ref == pod_ref)
            events = pod["scheduler_events"]
            reason = " ".join(events[-1]["restrictions"]).casefold()
            request = memory_request_lower_bound(self.ledger.raw(pod_ref))
            if request and "insufficient memory" in reason and all(item == events[-1] for item in events):
                self.read_inventory(pod_ref, event, remaining)
        # Recompute the gate after the prerequisite before deciding whether to spend on node details.
        super().follow_placement(candidate, event)

    def read_inventory(self, pod_ref, event, remaining):
        check = {"tool": INVENTORY_TOOL, "arguments": {}, "basis": pod_ref,
                 "supports": "The inventory identifies compatible nodes and their allocatable memory limits.",
                 "challenges": "The inventory is unavailable or does not match the observed scheduling event."}
        chosen, _ = select_check([check], self.ledger, self.registry)
        if chosen is None:
            return
        slots = frozenset({"node_inventory"})
        question = Question("Which nodes could host the observed Pending Pod?",
                            (Branch("supports", slots, "Observed node inventory resolves the placement domain."),))
        selection = select(question, set(), [Action(INVENTORY_TOOL, slots)], set(), remaining, "cdea")
        if selection["selected"] is None:
            return
        response = self.tools.execute(chosen["tool"], chosen["arguments"])
        ref = min((0, *(entry["step"] for entry in self.ledger.entries))) - 1
        record = StepRecord(ref, "", "", action_type="tool", action_name=chosen["tool"],
                            action_input=chosen["arguments"], observation=response.get("observation"),
                            error=response.get("error"), tool_latency=response.get("latency"))
        self.ledger.append(record)
        event.setdefault("placement_prerequisites", []).append(
            {"selection": selection, "check": chosen, "evidence": self.ledger.entries[-1],
             "observation": record.observation})
