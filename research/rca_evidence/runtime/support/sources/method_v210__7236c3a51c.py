"""Allocate a caller-specified budget to gaps identified in observed evidence."""

from controller import AdmissionInvestigation, Check, SelectorInvestigation
from mechanism_evidence import deployment_counts
from method_v29 import PathControl


class BudgetControl(PathControl):
    def __init__(self, public, tool_limit):
        super().__init__(public)
        self.tool_limit = tool_limit
        self.model_remaining = None

    @property
    def remaining(self):
        return self.tool_limit - len(self.attempted)

    def build(self, state):
        self.model_remaining = state.max_steps - state.current_step
        return super().build(state)

    def compact_context(self):
        return super().compact_context() | {"tool_budget_left": self.remaining,
                                            "model_budget_left": self.model_remaining}

    def offer(self, question, check):
        return {} if check.signature in self.attempted else {question: check}

    def available(self):
        if self.remaining <= 0 or self.model_remaining == 1:
            return {}
        if "services" not in self.stage:
            return self.offer("map_service_addresses", self.listing("services", "services"))
        if not self.workload:
            return self.discover()
        if self.task is None:
            return {}
        if self.workload not in self.links:
            error_logs = self.log_check("GetErrorLogs")
            counts = deployment_counts(self.task.value("deployment", {}).get("replicas"))
            empty_caller = self.workload == error_logs.arguments["service_name"] and counts and counts[1] == 0
            if not empty_caller and (questions := self.offer("locate_failure_destination", error_logs)):
                return questions
        return self.verify_local() or self.verify_association()

    def discover(self):
        if not self.links and not self.discovery:
            if questions := self.offer("locate_failure_destination", self.log_check("GetRecentLogs")):
                return questions
            if questions := self.offer("discover_workloads_with_missing_ready_replicas",
                                       self.listing("discover_deployment_readiness", "deployments")):
                return questions
            if questions := self.offer("locate_failure_destination", self.log_check("GetErrorLogs")):
                return questions
        candidates = self.links or self.discovery
        if candidates:
            return {f"inspect_workload_{name}": check for name in sorted(candidates)
                    if (check := self.described("initial_deployment", "deployment", name)).signature not in self.attempted}
        return self.offer("find_availability_observation", Check("availability_alerts", "GetAlerts", {}))

    def verify_local(self):
        task = self.task
        if isinstance(task, SelectorInvestigation):
            if self.workload not in self.links:
                replica = task.value("deployment", {}).get("replica")
                pods = task.value("pod_candidates", [])
                if replica and not task.value("replica"):
                    candidate = self.described("replica", "replicaset", replica)
                elif task.value("replica") and not pods:
                    candidate = self.listing("pod_candidates", "pods")
                elif len(pods) == 1 and self.pod_signals is None:
                    candidate = self.described("pod_detail", "pod", pods[0])
                else:
                    candidate = None
                if candidate and (questions := self.offer(f"verify_{candidate.role}", candidate)):
                    return questions
            if self.pod_signals:
                if self.pod_signals["failed_liveness_ports"]:
                    listener = Check("runtime_listener", "GetRecentLogs", {"namespace": self.ns,
                                                                            "service_name": self.workload})
                    if questions := self.offer("verify_application_listener", listener):
                        return questions
                if self.pod_signals["affinity_rejections"] and self.affinity:
                    if questions := self.offer("verify_nodes_against_required_affinity",
                                               Check("node_affinity_conditions", "GetClusterConfiguration", {})):
                        return questions
                if any(self.pod_signals[key] for key in ("dns_pull_hosts", "failed_liveness_ports", "affinity_rejections")):
                    return self.bundle_query()
        if "endpoints" not in self.stage:
            if questions := self.offer("verify_service_endpoints", self.listing("endpoints", "endpoints")):
                return questions
        check = task.next_check(self.attempted, self.remaining)
        if check:
            return {f"verify_{check.role}": check}
        if isinstance(task, AdmissionInvestigation) and task.value("rejections", {}).get("account"):
            if questions := self.offer("check_current_account_presence", self.listing("account_list", "serviceaccounts")):
                return questions
        return self.bundle_query()

    def bundle_query(self):
        return self.offer("bind_service_to_workload", Check("bundle", "GetAppYAML", {"app_name": self.workload}))

    def verify_association(self):
        if self.workload in self.links:
            return {}
        if questions := self.offer("find_availability_observation", Check("availability_alerts", "GetAlerts", {})):
            return questions
        if self.remaining >= 2:
            topology = Check("upstream_topology", "GetServiceDependencies", {"service_name": self.workload})
            if questions := self.offer("find_observed_upstream", topology):
                return questions
        known = set().union(*self.services.values())
        for tool in ("GetErrorLogs", "GetRecentLogs"):
            callers = {f"verify_failed_upstream_{name}": check for name in self.upstreams if name in known
                       if (check := Check("upstream_failure_log", tool, {"namespace": self.ns, "service_name": name}))
                       .signature not in self.attempted}
            if callers:
                return callers
        return {}

    def before_action(self, state, name, body):
        if not self.offers and self.final_case is None and name != "PilotFailure":
            event = {"step": state.current_step + 1, "model_action": name, "model_fields": body}
            self.timeline.append(event)
            self.in_flight = None
            exhausted = self.remaining <= 0 or self.model_remaining == 1
            return self.control(event, "max_steps" if exhausted else "abstain", "scoped_evidence_not_available")
        return super().before_action(state, name, body)
