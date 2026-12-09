"""Execute CDEA's bounded workload-inventory recommendation from observed inputs."""

from dataclasses import replace
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "v3.1具名工作负载在线验收"
sys.path.insert(0, str(PRIOR))

from bound_template_online import BoundTemplateASRS, QuotaContext, kernel
from creation_failure import observed_creation
from quota_scope import observations
from run_pilot import rows


ROUTE_KIND = "pod_inventory_to_active_controller"
DEPLOYMENT_COLUMNS = ["NAME", "READY", "UP-TO-DATE", "AVAILABLE", "AGE"]


def incomplete_deployments(listing):
    table = rows(listing, DEPLOYMENT_COLUMNS)
    lines = [line for line in listing.splitlines() if line.strip()]
    if not table or len(table) != len(lines) - 1:
        return None
    incomplete = []
    for name, row in table.items():
        ready = re.fullmatch(r"(\d+)/(\d+)", row[1]) if len(row) == len(DEPLOYMENT_COLUMNS) else None
        if not ready:
            return None
        if int(ready[1]) < int(ready[2]):
            incomplete.append(name)
    return sorted(incomplete)


class WorkloadInventoryASRS(BoundTemplateASRS):
    def __init__(self, *args, settings, review_model, controller_route, template_route, workload_route):
        super().__init__(*args, settings=settings, review_model=review_model, controller_route=controller_route,
                         template_route=template_route)
        self.workload_route = workload_route and settings.acquisition == "cdea"
        self.workload_attempted = False
        self.workload_advisor = kernel.r.BudgetAdvisor(None, self.registry, self.tools, settings.acquisition)

    def after_action(self, state, step):
        result = super().after_action(state, step)
        if (not self.workload_route or self.workload_attempted or self.controller_evidence or state.finished
                or result.action_type != "tool" or result.action_name != "GetResources" or result.error):
            return result
        args = result.action_input
        if (args.get("namespace") == self.ledger.namespace and kernel.core.resource_type(args) == "pods"
                and not args.get("name") and not args.get("label_selector")):
            self.follow_pod_inventory(state, result.step_id)
        return result

    def follow_pod_inventory(self, state, trigger):
        history = self.ledger.steps
        scoped_state = replace(state, history=history)
        if kernel.core.scheduling_scope(scoped_state):
            return
        advisor = self.workload_advisor
        advisor.history, advisor.check_evidence = history, {}
        question, checks, refs = advisor.choices(scoped_state)
        expected = {"namespace": self.ledger.namespace, "resource_type": "deployments"}
        if (len(checks) != 1 or refs != [trigger] or checks[0].tool != "GetResources"
                or checks[0].arguments != expected):
            return

        self.workload_attempted = True
        event = {"route_kind": ROUTE_KIND, "trigger_step": trigger, "source_steps": refs}
        self.controller_runs.append(event)
        if self.tools.remaining < 3 or self.agent.remaining < 2:
            event["status"] = "shared_budget"
            return
        actions = {"deployment_inventory": {"tool": checks[0].tool, "arguments": checks[0].arguments,
                   "basis": trigger, "supports": "A Deployment shows fewer ready than desired replicas.",
                   "challenges": "All listed Deployments meet their desired replica readiness."}}
        if not self.follow_check(actions, question, event):
            event["status"] = "inventory_not_selected"
            return
        listing = event["unified_followups"][-1]
        incomplete = (incomplete_deployments(listing["observation"])
                      if listing["evidence"]["status"] == "observed" else None)
        event["incomplete_deployments"] = incomplete
        if incomplete is None or len(incomplete) != 1:
            event["status"] = ("inventory_unverified" if incomplete is None else
                               "multiple_under_ready" if incomplete else "no_under_ready")
            return

        deployment, = incomplete
        if not self.describe("deployment", deployment, listing["evidence"]["step"], event):
            event["status"] = "deployment_not_selected"
            return
        active = observed_creation(observations(self.ledger), "single_observed_snapshot", self.ledger.namespace, deployment)
        if not active:
            event["status"] = "creation_failure_unverified"
            return
        if not self.describe("replicaset", active["replicaset"], active["deployment_observation"], event):
            event["status"] = "replicaset_not_selected"
            return
        self.refresh_quota_notice(trigger)
        evidence = self.controller_evidence
        event["status"] = "quota_verified" if evidence and evidence["finding"]["details"]["deployment"] == deployment else "quota_unverified"

    def describe(self, kind, name, basis, event):
        check = {"tool": "DescribeResource", "arguments": {"resource_type": kind, "name": name,
                 "namespace": self.ledger.namespace}, "basis": basis,
                 "supports": "The named controller provides scoped failed-creation evidence.",
                 "challenges": "The named controller does not verify the proposed creation failure."}
        return self.follow_check({kind: check}, f"Inspect the observed {kind}.", event)
