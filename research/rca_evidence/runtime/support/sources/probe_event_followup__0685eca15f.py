"""Bind a typed availability gap to a same-Pod event lookup and a fresh review."""

from dataclasses import asdict, replace
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1调度缺证据在线对照"))

from directed_gap import DirectedGapASRS, pilot
from quota_scope import observations


EVENT_TOOL = "GetPodSchedulingEvents"
SERVING_GAP = "observed_applicable_provider_serving"
UID = re.compile(r"[a-fA-F0-9-]{16,64}")


def objects(ledger, tool):
    results = []
    for record in observations(ledger).values():
        if record.tool != tool:
            continue
        try:
            value = json.loads(record.text)
        except (TypeError, ValueError):
            continue
        if isinstance(value, dict):
            results.append((record, value))
    return results


def observed_probe(ledger):
    candidates = [(row, probe) for row, probe in objects(ledger, "GetProbeScheduling") if not row.arguments
                  and isinstance(probe.get("uid"), str) and UID.fullmatch(probe["uid"])
                  and probe.get("scheduler") and probe.get("source_receipt")]
    if len(candidates) == 1:
        return candidates[0]
    return None


def bound_assignment(ledger, finding):
    current = observed_probe(ledger)
    providers = finding.details.get("providers", {})
    if not current or not providers:
        return None
    probe_record, probe = current
    for record, receipt in objects(ledger, EVENT_TOOL):
        if (record.arguments != {"pod_uid": probe["uid"], "namespace": ledger.namespace}
                or receipt.get("pod_uid") != probe["uid"] or receipt.get("namespace") != ledger.namespace
                or receipt.get("source_receipt") != probe["source_receipt"] or receipt.get("scheduler") != probe["scheduler"]
                or receipt.get("reason") != "Scheduled" or not receipt.get("event_uid") or not receipt.get("lease_uid")
                or receipt.get("assigned_node") != probe.get("assigned_node") or not receipt.get("assigned_node")
                or receipt.get("reporting_node") not in providers):
            continue
        return probe_record.id, record.id, receipt
    return None


class FollowupASRS(DirectedGapASRS):
    def __init__(self, *args, automatic, **kwargs):
        super().__init__(*args, **kwargs)
        self.automatic = automatic
        self.event_attempted = False
        prior = self.base_scope

        def scope(ledger, candidate):
            previous = prior(ledger, candidate)
            if (candidate["root_cause"] != pilot.AVAILABLE or previous.status != "unresolved"
                    or previous.details.get("missing") != [SERVING_GAP]):
                return previous
            proof = bound_assignment(ledger, previous)
            if not proof:
                return previous
            probe_ref, event_ref, receipt = proof
            name = receipt["reporting_node"]
            refs = tuple(dict.fromkeys((*previous.refs, probe_ref, event_ref)))
            if previous.details.get("bound_runtime_states", {}).get(name) == "stopped":
                return replace(previous, status="competing", refs=refs,
                               reason="The bound assignment conflicts with the observed state of its reporter.")
            details = previous.details | {"function_status": "serving", "serving_nodes": [name], "missing": [],
                                          "assignment_receipt": receipt, "assignment_refs": [probe_ref, event_ref]}
            return replace(previous, status="supported", refs=refs, details=details,
                           reason="The same-window event binds successful Pod scheduling to an applicable provider.")

        self.base_scope = scope

    def hold(self, state, step, event, decision, reason):
        scope = event.get("scope_finding", {})
        if (not self.automatic or self.event_attempted or self.settings.goal != pilot.r.SNAPSHOT_GOAL
                or decision != "abstain" or event.get("verdict") != "supported" or event.get("alternate_supported")
                or scope.get("details", {}).get("missing") != [SERVING_GAP]
                or EVENT_TOOL not in self.registry or self.tools.remaining < 1 or self.agent.remaining < 2):
            return super().hold(state, step, event, decision, reason)
        current = observed_probe(self.ledger)
        if not current:
            return super().hold(state, step, event, decision, reason)
        basis, probe = current
        check = {"tool": EVENT_TOOL, "arguments": {"pod_uid": probe["uid"], "namespace": self.ledger.namespace},
                 "basis": basis.id, "supports": "A same-Pod Scheduled event identifies an applicable reporting provider.",
                 "challenges": "The Pod has no matched event that identifies a serving provider."}
        self.event_attempted = True
        if not self.follow_check({"matched_assignment": check}, "Verify the assignment reporter for the observed Pod.", event):
            return super().hold(state, step, event, decision, reason)
        event["gap_followup"] = {"gap": SERVING_GAP, "available_checks": [check], "observation_based_on": basis.id}
        refreshed = self.base_scope(self.ledger, event["lead_candidate"])
        event["scope_after_followup"] = asdict(refreshed)
        if refreshed.status != "supported":
            return super().hold(state, step, event, decision, refreshed.reason)
        self.pending = {"reason": "A new recorded observation closes the availability gap. Draft again using the original format.",
                        "scope": asdict(refreshed), "new_observation": event["unified_followups"][-1]["observation"]}
        return super().hold(state, step, event, "continue", self.pending["reason"])
