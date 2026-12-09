"""Reuse symmetric placement checks when the reviewer changes the leading cause."""

from claim_review import DEFINITIONS
from inventory_followup import InventoryFollowupHooks
from placement_readout import minimal_blocker_sets
from symmetric_placement_review import resolve_scope_disagreement


PENDING_OBSERVATION = "pending_or_unschedulable_pod"


def assessed_predictions(ledger, lead, alternate, predictions):
    """Keep symptoms in the report while excluding confirmed symptoms from causal competition."""
    obj = lead["fault_object"]
    if not obj.startswith("app/") or PENDING_OBSERVATION in DEFINITIONS:
        return predictions, []
    pods = {pod["name"]: (ref, pod) for ref, pod in ledger.facts("pod")}
    pending = [(ref, pod["name"]) for ref, pod in pods.values()
               if (pod["labels"] or {}).get("app") == obj[4:] and pod["status"] == "Pending" and pod["scheduler_events"]]
    if len(pending) != 1:
        return predictions, []
    ref, pod = pending[0]
    kept, observed = [], []
    for row in predictions:
        if (row["fault_object"] == obj and row["root_cause"] == PENDING_OBSERVATION
                and row["rank"] not in (lead["rank"], alternate["rank"])):
            observed.append({"candidate": row, "pod": pod, "source_step": ref})
        else:
            kept.append(row)
    return kept, observed


class DisagreementFollowupHooks(InventoryFollowupHooks):
    def __init__(self, *args, review_model=None, symptom_aware=True):
        super().__init__(*args, review_model=review_model)
        self.symptom_aware = symptom_aware

    def hold(self, state, step, event, decision, reason):
        if decision in ("continue", "abstain") and event.get("alternate_supported"):
            lead, alternate = event["lead_candidate"], event["reviewed_candidate"]
            predictions = event["draft"]["top_3_predictions"]
            if self.symptom_aware:
                predictions, observed = assessed_predictions(self.ledger, lead, alternate, predictions)
                event["observation_only_candidates"] = observed
            audit, supported = resolve_scope_disagreement(self.ledger, lead, alternate, predictions)
            event["candidate_scope_audit"] = audit
            if supported:
                self.pending = None
                event.update(decision="accept", selected_check=None, accepted_candidate=lead, scope_finding=supported,
                             scope_resolution="lead_supported_and_selector_objection_undercut",
                             reason="The observed selector matches nodes and the leading mechanism blocks them all.")
                return step

        scope = event.get("scope_finding") or {}
        details = scope.get("details", {})
        if scope.get("status") == "competing" and details.get("nodes") and details.get("blocked_nodes"):
            witnesses = minimal_blocker_sets(details["nodes"], details["blocked_nodes"])
            if witnesses and all(len(witness) > 1 for witness in witnesses):
                event["joint_placement_evidence"] = {
                    "pod": details["pod"], "source_steps": scope["refs"], "nodes": details["nodes"],
                    "blocked_nodes": details["blocked_nodes"], "minimal_blocker_sets": witnesses,
                    "scope": scope["scope"], "incident_first_cause": "unverified"}
        return super().hold(state, step, event, decision, reason)
