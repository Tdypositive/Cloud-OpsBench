"""Execute a source-bound controller route as each observed prerequisite arrives."""

import json
from dataclasses import asdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "v3.1配额接入验收"
sys.path.insert(0, str(PRIOR))

import run_v31_r2 as previous
from controller_route_audit import next_controller_check
from quota_scope import CPU_QUOTA, quota_finding

r = previous.r
core = previous.core
OBSERVED_PREREQUISITES = {"GetResources", "GetAppYAML", "GetErrorLogs", "GetRecentLogs", "DescribeResource"}


class ControllerASRS(previous.OnlineQuotaASRS):
    def __init__(self, *args, settings, review_model, controller_route):
        super().__init__(*args, settings=settings, review_model=review_model)
        self.controller_route = controller_route and settings.acquisition != "native"
        self.controller_runs = []
        self.controller_evidence = None
        self.attempted_controller_actions = set()

    def observe_controller(self, trigger):
        event = {"trigger_step": trigger}
        for _ in range(2):
            check = next_controller_check(self.ledger)
            if not check:
                break
            signature = core.action_key(check["tool"], check["arguments"])
            if signature in self.attempted_controller_actions:
                break
            self.attempted_controller_actions.add(signature)
            if self.tools.remaining < 1 or self.agent.remaining < 2:
                event["unresolved"] = "shared_budget"
                break
            identity = check["arguments"]["resource_type"]
            if not self.follow_check({identity: check}, f"Inspect the observed {identity}.", event):
                event["unresolved"] = "no_admissible_new_action"
                break
        # Reassess the current ledger even if a later read exposes conflicting scope.
        candidate = {"fault_object": "namespace/" + self.ledger.namespace, "root_cause": CPU_QUOTA}
        finding = quota_finding(self.ledger, candidate)
        self.controller_evidence = {"candidate": candidate, "finding": asdict(finding)} if finding.status == "supported" else None
        if "unified_followups" in event or "unresolved" in event:
            event["finding"] = asdict(finding)
            self.controller_runs.append(event)

    def after_action(self, state, step):
        result = super().after_action(state, step)
        if (self.controller_route and step.action_type == result.action_type == "tool"
                and step.action_name in OBSERVED_PREREQUISITES and not result.error and not state.finished):
            self.observe_controller(step.step_id)
        return result


class ControllerContext(r.RunContext):
    def build(self, state):
        prompt = super().build(state)
        evidence = getattr(self.hooks, "controller_evidence", None)
        if not evidence:
            return prompt
        finding, info = evidence["finding"], evidence["finding"]["details"]
        # Use one checked event and its refs; keep the rest in the ledger for independent review.
        summary = {"candidate": evidence["candidate"], "deployment": info["deployment"], "replicaset": info["replicaset"],
                   "scope": finding["scope"], "rejection_example": info["attempts"][0],
                   "source_steps": finding["refs"], "reported_incident_link": info["incident_link"]}
        return (prompt + "\n\nObserved controller rejection candidate. This is verified evidence of the "
                "captured controller's rejection. The reported request link remains unverified.\n"
                + json.dumps(summary, ensure_ascii=False))
