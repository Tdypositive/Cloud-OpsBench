"""Bind a verified node cordon to the affected workload for snapshot submission."""

from dataclasses import asdict, replace
import json

from claim_review import DEFINITIONS
from disagreement_followup import DisagreementFollowupHooks
from placement_readout import assess_with_placement_readout
from run_pilot import field
from runtime.core import OutputParser
from scope_gate import CORDON
from selector_joint_policy import assess_selector_and_placement
from symmetric_placement_review import same_placement


def cause_and_object(candidate):
    return candidate["root_cause"], candidate["fault_object"]


def bind_cordon_candidate(ledger, predictions, lead, reviewed):
    if "(Requires Target: APP)" not in DEFINITIONS.get(CORDON, ""):
        return None
    targets = {row["fault_object"] for row in predictions if row["fault_object"].startswith("app/")}
    if len(targets) != 1:
        return None
    obj, = targets
    nodes = [row for row in predictions if row["root_cause"] == CORDON and row["fault_object"].startswith("node/")]
    if len(nodes) != 1 or not obj[4:] or lead["fault_object"] != obj or reviewed["fault_object"] != obj:
        return None
    candidate, = nodes
    node = candidate["fault_object"][5:]
    normalized = candidate | {"fault_object": obj}
    if not node or any(cause_and_object(row) == cause_and_object(normalized) for row in predictions):
        return None

    proof = assess_with_placement_readout(ledger, normalized)
    details = proof.details
    view = details.get("placement_readout", {})
    if (proof.status != "supported" or not details.get("selector") or details.get("nodes") != [node]
            or details.get("blocked_nodes", {}).get(CORDON) != [node]
            or view.get("minimal_blocker_sets") != [[CORDON]]
            or len({ledger.raw(ref) for ref, _ in ledger.facts("cluster")}) != 1):
        return None
    pod_ref = proof.refs[0]
    pod_texts = {ledger.raw(ref) for ref, pod in ledger.facts("pod") if pod["name"] == details["pod"]}
    raw = ledger.raw(pod_ref)
    if (pod_texts != {raw} or field(raw, "Name") != details["pod"] or field(raw, "Namespace") != ledger.namespace
            or field(raw, "Status") != "Pending" or field(raw, "Node") != "<none>"):
        return None

    alternatives = {cause_and_object(row): assess_selector_and_placement(ledger, row)
                    for row in predictions if row is not candidate}
    for essential in (lead, reviewed):
        finding = alternatives.get(cause_and_object(essential))
        if not finding or finding.status != "competing" or not same_placement(proof, finding):
            return None
    if any(finding.status == "supported" for finding in alternatives.values()):
        return None
    return {"source_candidate": candidate, "affected_object": obj, "mechanism_object": candidate["fault_object"],
            "normalized_candidate": normalized, "proof": asdict(proof),
            "alternative_findings": [asdict(finding) for finding in alternatives.values()],
            "incident_first_cause": "unverified"}


class WorkloadBindingHooks(DisagreementFollowupHooks):
    def hold(self, state, step, event, decision, reason):
        if decision in ("continue", "abstain") and event.get("verdict") == "supported":
            draft = event["draft"]
            predictions = draft["top_3_predictions"]
            binding = bind_cordon_candidate(self.ledger, predictions, event["lead_candidate"], event["reviewed_candidate"])
            if binding:
                original = binding["source_candidate"]
                ordered = [binding["normalized_candidate"], *(row for row in predictions if row is not original)]
                ranked = [row | {"rank": rank} for rank, row in enumerate(ordered, 1)]
                proof = binding["proof"]["details"]
                selector = ", ".join(f"{key}={value}" for key, value in sorted(proof["selector"].items()))
                node, = proof["nodes"]
                evidence = (f"Observed Pending Pod {proof['pod']} requires node labels {selector}. "
                            f"{node} is the only recorded match and is cordoned. "
                            "The Pod's recorded scheduling event includes unschedulable nodes.")
                corrected = draft | {"key_evidence_summary": evidence, "top_3_predictions": ranked}
                if OutputParser().validate_submit_payload(corrected) is None:
                    self.pending = None
                    event.update(decision="accept", selected_check=None, scope_finding=binding["proof"],
                                 accepted_candidate=ranked[0], workload_binding=binding, reason=evidence)
                    return replace(step, action_input=corrected, final_answer=json.dumps(corrected, ensure_ascii=False))
        return super().hold(state, step, event, decision, reason)
