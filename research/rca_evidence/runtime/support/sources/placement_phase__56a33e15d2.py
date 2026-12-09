"""Limit verified placement conclusions to their observed stage and object."""

import json
import re
from dataclasses import replace

from conflict_evidence import ConflictEvidenceHooks
from disagreement_followup import assessed_predictions
from run_pilot import field
from runtime.core import OutputParser
from symmetric_placement_review import resolve_scope_disagreement


NETWORK_HYPOTHESES = {"node_network_delay", "node_network_packet_loss"}
NETWORK_OBSERVATIONS = {"GetAlerts", "GetRecentLogs", "GetErrorLogs", "CheckServiceConnectivity", "CheckNodeServiceStatus"}
SNAPSHOT_PLACEMENT = "snapshot_current_placement"


def placement_network_boundary(ledger, supported, candidate):
    obj = candidate["fault_object"]
    if not obj.startswith("node/") or candidate["root_cause"] not in NETWORK_HYPOTHESES:
        return None
    details = supported["details"]
    refs = supported["refs"]
    if supported["status"] != "supported" or len(refs) != 2 or obj[5:] not in details.get("nodes", ()):
        return None
    pod_ref, cluster_ref = refs
    pod_name = details["pod"]
    raw = ledger.raw(pod_ref)
    clusters = ledger.facts("cluster")
    if (len({ledger.raw(ref) for ref, _ in clusters}) != 1
            or {ledger.raw(ref) for ref, pod in ledger.facts("pod") if pod["name"] == pod_name} != {raw}
            or field(raw, "Name") != pod_name or field(raw, "Namespace") != ledger.namespace
            or field(raw, "Node") != "<none>" or field(raw, "Status") != "Pending"
            or not re.search(r"(?m)^\s*PodScheduled[ \t]+False[ \t]*\r?$", raw)
            or any(e["tool"] in NETWORK_OBSERVATIONS and e["status"] == "observed" for e in ledger.entries)):
        return None
    _, cluster = ledger.latest("cluster")
    node = next((n for n in cluster["nodes"] if n["name"] == obj[5:]), None)
    if (not node or node["status"] != "Ready"
            or str((node.get("conditions") or {}).get("NetworkUnavailable")).casefold() == "true"):
        return None
    return {"candidate": candidate, "placement_binding": "pod_not_assigned_to_node",
            "observed_node_status": node["status"], "source_steps": [pod_ref, cluster_ref],
            "current_placement_relevance": "no_bound_workload_traffic_path",
            "upstream_or_reported_incident_cause": "unverified"}


class PlacementPhaseHooks(ConflictEvidenceHooks):
    def __init__(self, *args, review_model=None, attribution_goal="reported_incident"):
        super().__init__(*args, review_model=review_model)
        self.attribution_goal = attribution_goal

    def hold(self, state, step, event, decision, reason):
        if event.get("alternate_supported") and decision in ("continue", "abstain") and not event.get("valid_checks"):
            lead, alternate = event["lead_candidate"], event["reviewed_candidate"]
            draft = event["draft"]
            predictions, _ = assessed_predictions(self.ledger, lead, alternate, draft["top_3_predictions"])
            audit, strict = resolve_scope_disagreement(self.ledger, lead, alternate, predictions)
            leading = next((row["finding"] for row in audit if (row["fault_object"], row["root_cause"])
                            == (lead["fault_object"], lead["root_cause"])), None)
            boundaries = []
            if not strict and leading and leading["status"] == "supported":
                for row in predictions:
                    if row["rank"] not in (lead["rank"], alternate["rank"]):
                        boundary = placement_network_boundary(self.ledger, leading, row)
                        if boundary:
                            boundaries.append(boundary)
            if boundaries:
                deferred = {row["candidate"]["rank"] for row in boundaries}
                _, proof = resolve_scope_disagreement(
                    self.ledger, lead, alternate, [row for row in predictions if row["rank"] not in deferred])
                if proof:
                    detail = proof["details"]
                    explanation = (f"Pod {detail['pod']} is Pending and unscheduled. "
                                   f"The observed placement blocker {lead['root_cause']} excludes all matching "
                                   f"nodes ({', '.join(detail['nodes'])}) in this snapshot.")
                    event["verified_local_placement"] = proof
                    event["placement_phase_boundaries"] = boundaries
                    event["upstream_cause"] = "unverified"
                    if self.attribution_goal == SNAPSHOT_PLACEMENT:
                        output = draft | {"key_evidence_summary": explanation}
                        if OutputParser().validate_submit_payload(output) is None:
                            self.pending = None
                            event.update(decision="accept", accepted_candidate=lead, selected_check=None,
                                         scope_finding=proof, candidate_scope_audit=audit,
                                         scope_resolution="verified_immediate_placement_blocker", reason=explanation)
                            return replace(step, action_input=output, final_answer=json.dumps(output, ensure_ascii=False))
        return super().hold(state, step, event, decision, reason)
