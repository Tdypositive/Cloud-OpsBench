"""Bounded CDEA and ASRS adapter for the local CloudOpsBench integration pilot."""

import json
import re
from dataclasses import dataclass, replace

from harness.hooks import HarnessHooks
from runtime.core import ToolExecutor

from run_pilot import (
    Action, CPU_QUOTA, MISSING_ACCOUNT, choose, cpu, described_pod, field,
    label_map, named, response_status, rows, selector_verdict, sha,
)

INTERNAL = "PilotControllerDecision"


@dataclass(frozen=True)
class Check:
    role: str
    tool: str
    arguments: dict

    @property
    def signature(self):
        return f"{self.tool}:{json.dumps(self.arguments, sort_keys=True)}"


@dataclass(frozen=True)
class Claim:
    object_id: str
    mechanism: str
    scope: str

    @property
    def rendered_cause(self):
        return f"{self.mechanism} [scope: {self.scope}]"

    @property
    def identity(self):
        return self.object_id, self.rendered_cause


class Investigation:
    """The evidence store and tool templates for one fixed pilot question."""

    def __init__(self, namespace):
        self.namespace = namespace
        self.facts = {}
        self.considered_actions = []

    def value(self, key, default=None):
        return self.facts.get(key, {}).get("value", default)

    def put(self, key, value, step, depends_on=(), *, candidate=False):
        prior = [ref for dep in depends_on for ref in self.facts[dep]["steps"]]
        self.facts[key] = {"value": value, "steps": sorted({step, *prior}),
                           "status": "unbound_candidate" if candidate else "verified_observation"}

    def lookup(self, role, kind, name=None, *, describe=False, **kwargs):
        arguments = {"resource_type": kind, "namespace": self.namespace, **kwargs}
        if name is not None:
            arguments["name"] = name
        return Check(role, "DescribeResource" if describe else "GetResources", arguments)

    def next_check(self, attempted, remaining):
        self.considered_actions = []
        if remaining == 0:
            return None
        check = self.focus(attempted, remaining)
        return check if check and check.signature not in attempted else None

    def bind_deployment(self, raw, requested, step):
        replica = field(raw, "NewReplicaSet").split()
        if not named(raw, self.namespace, requested) or not replica or replica[0] == "<none>":
            return
        dependencies = ("workload_candidate",) if "workload_candidate" in self.facts else ()
        self.put("deployment", {
            "name": requested, "replica": replica[0], "account": field(raw, "Service Account"),
            "replicas": field(raw, "Replicas"), "old_replicas": field(raw, "OldReplicaSets"),
            "failed_create": bool(re.search(r"ReplicaFailure\s+True\s+FailedCreate", raw)),
        }, step, dependencies)

    def owns_replica(self, raw, name):
        app = self.value("deployment")["name"]
        return named(raw, self.namespace, name) and field(raw, "Controlled By") == f"Deployment/{app}"


class SelectorInvestigation(Investigation):
    question = "selector_all_excluded"

    def __init__(self, namespace, workload):
        super().__init__(namespace)
        self.workload = workload

    def focus(self, attempted, remaining):
        if "selector" not in self.facts:
            return self.lookup("selector", "service", self.workload, describe=True)
        if "deployment" not in self.facts:
            return self.lookup("deployment", "deployment", self.workload, describe=True)
        if "replica" not in self.facts:
            return self.lookup("replica", "replicaset", self.value("deployment")["replica"], describe=True)
        if "pod_candidates" not in self.facts:
            return self.lookup("pod_candidates", "pods")
        if self.review()["mechanism"] != "unknown" or len(self.value("pod_candidates")) != 1:
            return None

        pod = self.value("pod_candidates")[0]
        describe = self.lookup("pod_detail", "pod", pod, describe=True)
        labels = self.lookup("pod_labels", "pods", pod, show_labels=True)
        alternatives = {check.signature: check for check in (describe, labels)}
        self.considered_actions = [{"tool": check.tool, "arguments": check.arguments}
                                   for check in alternatives.values()]
        actions = [
            Action(describe.signature, frozenset({"pod_owner", "pod_labels"})),
            Action(labels.signature, frozenset({"pod_labels"}), frozenset({"pod_owner"})),
        ]
        branches = [("supports", {"complete", "pod_owner", "pod_labels"}),
                    ("refutes", {"pod_owner", "pod_labels"})]
        slots = set(self.facts)
        if self.complete_proxy():
            slots.add("complete")
        chosen = choose(slots, branches, actions, attempted, remaining, "cdea")
        return alternatives.get(chosen)

    def complete_proxy(self):
        deployment = self.value("deployment", {})
        return (deployment.get("old_replicas") == "<none>"
                and bool(re.search(r"1 desired .*?\| 1 total", deployment.get("replicas", "")))
                and self.value("replica", {}).get("replicas") == "1 current / 1 desired"
                and len(self.value("pod_candidates", [])) == 1)

    def observe(self, check, raw, step):
        role = check.role
        name = check.arguments.get("name")
        if role == "selector" and named(raw, self.namespace, name):
            selector = label_map(field(raw, "Selector"))
            if selector:
                self.put(role, selector, step)
        elif role == "deployment":
            self.bind_deployment(raw, name, step)
        elif role == "replica" and self.owns_replica(raw, name):
            self.put(role, {"name": name, "replicas": field(raw, "Replicas")}, step, ("deployment",))
        elif role == "pod_candidates":
            replica = self.value("replica")["name"]
            pods = rows(raw, ["NAME", "READY", "STATUS"])
            candidates = sorted(pod for pod in pods if pod.startswith(replica + "-"))
            if candidates:
                self.put(role, candidates, step, ("replica",), candidate=True)
        elif role == "pod_detail":
            owner, labels = described_pod(raw, self.namespace, name, self.value("replica")["name"])
            if owner:
                self.put("pod_owner", name, step, ("pod_candidates",))
                if labels is not None:
                    self.put("pod_labels", labels, step, ("pod_owner",))
        elif role == "pod_labels" and self.value("pod_owner") == name:
            fields = rows(raw, ["NAME", "READY", "STATUS"]).get(name)
            labels = label_map(fields[-1]) if fields and "LABELS" in raw.splitlines()[0].split() else None
            if labels is not None:
                self.put("pod_labels", labels, step, ("pod_owner",))

    def review(self):
        labels = self.value("pod_labels")
        verdict = selector_verdict(self.value("selector"), [labels] if labels is not None else [],
                                   self.complete_proxy())
        return {"mechanism": verdict, "association": "unknown", "eligible": False,
                "gaps": ["incident_association"] if verdict == "supports" else ["selector_verdict"]}


class AdmissionInvestigation(Investigation):
    question = "current_creation_blocker"

    def focus(self, attempted, remaining):
        if "workload_candidate" not in self.facts:
            return self.lookup("workload_candidate", "deployments")
        if "deployment" not in self.facts:
            return self.lookup("deployment", "deployment", self.value("workload_candidate"), describe=True)
        if "rejections" not in self.facts:
            return self.lookup("rejections", "replicaset", self.value("deployment")["replica"], describe=True)
        quota = self.value("rejections", {}).get("quota")
        if not quota:
            return None
        quota_check = self.lookup("quota_now", "resourcequota", quota["name"], describe=True)
        events_check = self.lookup("cross_view", "events")
        # These two tasks address different gaps. Missing quota data does not
        # suppress the independent event-range check.
        return next((check for check in (quota_check, events_check)
                     if check.signature not in attempted), None)

    def observe_rejections(self, raw, name, step):
        if not self.owns_replica(raw, name):
            return
        account = self.value("deployment")["account"]
        rejected = [line.strip() for line in raw.splitlines() if re.match(r"\s*Warning\s+FailedCreate", line)]
        scoped = [line for line in rejected if f'pods "{name}-' in line]
        account_lines = [line for line in scoped if (match := MISSING_ACCOUNT.search(line))
                         and match[1] == account and f"{self.namespace}/{account}:" in line]
        quota_events = [(line, match) for line in scoped if (match := CPU_QUOTA.search(line))
                        and cpu(match[2]) + cpu(match[3]) > cpu(match[4])]
        quota = None
        quota_names = {match[1] for _, match in quota_events}
        if len(quota_names) == 1:
            # The shared message is a correspondence lead, not a verified event ID.
            representative = next((item for item in quota_events if "(combined from similar events)" in item[0]),
                                  quota_events[0])
            line, match = representative
            quota = {"name": match[1], "event_request": match[2], "age": line.split()[2],
                     "message": line[line.index("Error creating:"):]}
        requests = re.findall(r"(?m)^    Requests:\r?\n\s+cpu:\s*(\S+)", raw)
        request = requests[0] if len(requests) == len(re.findall(r"(?m)^    Requests:", raw)) == 1 else None
        self.put("rejections", {"replica": name, "account": account if account_lines else None,
                                "quota": quota, "request": request, "replicas": field(raw, "Replicas")},
                 step, ("deployment",))

    def observe(self, check, raw, step):
        role = check.role
        name = check.arguments.get("name")
        if role == "workload_candidate":
            deploys = rows(raw, ["NAME", "READY"])
            missing = [name for name, fields in deploys.items()
                       if len(fields) > 1 and re.fullmatch(r"0/[1-9]\d*", fields[1])]
            if len(missing) == 1:
                self.put(role, missing[0], step, candidate=True)
        elif role == "deployment":
            self.bind_deployment(raw, name, step)
        elif role == "rejections":
            self.observe_rejections(raw, name, step)
        elif role == "quota_now" and named(raw, self.namespace, name):
            match = re.search(r"(?m)^requests\.cpu\s+(\S+)\s+(\S+)", raw)
            if match:
                self.put(role, {"name": name, "used": match[1], "hard": match[2]}, step, ("rejections",))
        elif role == "cross_view":
            rejections = self.value("rejections")
            quota = rejections["quota"]
            object_text = f"replicaset/{rejections['replica']}"
            ages = [line.split()[0] for line in raw.splitlines() if object_text in line.split()
                    and line.endswith(quota["message"])]
            self.put(role, {"replicaset_age": quota["age"], "namespace_ages": ages,
                            "common_time_basis": "unverified", "same_message": bool(ages)},
                     step, ("rejections",))

    def review(self):
        rejected = self.value("rejections", {})
        current = self.value("quota_now")
        deployment = self.value("deployment", {})
        quota = rejected.get("quota")
        request = rejected.get("request")
        still_blocked = bool(current and quota and request and current["name"] == quota["name"]
                             and cpu(request) == cpu(quota["event_request"])
                             and cpu(current["used"]) + cpu(request) > cpu(current["hard"])
                             and deployment.get("failed_create")
                             and rejected.get("replicas") == "0 current / 1 desired")
        return {"mechanism": "supports" if quota else "unknown",
                "competing_account": "supported" if rejected.get("account") else "unknown",
                "quota_constraint_now": still_blocked, "time_order": "unknown",
                "competition_cleared": False, "eligible": False,
                "gaps": ["comparable_time_and_event_scope", "incident_association"] if quota
                else ["bound_creation_rejections"]}


class SubmissionFixture:
    question = "verified_submission_fixture"
    facts = {}

    def __init__(self, candidates):
        self.candidates = candidates
        self.qualified = candidates[0]

    def review(self):
        return {"mechanism": "supports", "association": "verified_by_fixture", "eligible": True,
                "verified_top1": self.qualified.identity, "gaps": []}

    def next_check(self, attempted, remaining):
        return None


class Controller(HarnessHooks):
    """Run ASRS before the native executor or successful Submit is reached."""

    def __init__(self, investigation, parser, tool_budget, repair_budget):
        self.investigation = investigation
        self.parser = parser
        self.tool_budget = tool_budget
        self.repair_budget = repair_budget
        self.attempted = set()
        self.timeline = []
        self.terminal = None
        self.active_question = None
        self.in_flight = None
        self.format_rejections = 0

    def validate_submit(self, payload):
        if error := self.parser.validate_submit_payload(payload):
            return error
        identities = [(item["fault_object"], item["root_cause"]) for item in payload["top_3_predictions"]]
        obj, cause = self.investigation.qualified.identity
        if identities[0][0] != obj:
            return "verified_top1_object_mismatch"
        if identities[0][1] != cause:
            return "verified_top1_mechanism_or_scope_mismatch"
        known = {claim.identity for claim in self.investigation.candidates}
        if len(set(identities)) != len(identities) or not set(identities) <= known:
            return "unknown_or_duplicate_candidate"
        return None

    def before_action(self, state, action_name, action_input):
        if self.terminal:
            raise RuntimeError("Attempted a new action after the controller terminal")
        self.in_flight = None
        if action_input.get("question") == self.investigation.question:
            self.active_question = self.investigation.question
        draft = action_input if action_name == "Submit" else None
        review = self.investigation.review()
        event = {"step": state.current_step + 1, "proposed_action": action_name,
                 "active_question": self.active_question, "review": review}
        self.timeline.append(event)
        if draft is not None:
            event["proposed_diagnosis"] = draft
            event["native_format_error"] = self.parser.validate_submit_payload(draft)
        if review["eligible"]:
            error = self.validate_submit(draft) if draft is not None else "payload_not_ready"
            if error is None:
                event.update(decision="accept", executed_action="Submit")
                return "Submit", draft
            self.format_rejections += 1
            decision = "continue" if self.format_rejections <= self.repair_budget else "format_incomplete"
            return self.control(event, decision, error)
        remaining = self.tool_budget - len(self.attempted)
        if remaining == 0:
            return self.control(event, "max_steps", "tool_budget_exhausted")
        check = (self.investigation.next_check(self.attempted, remaining)
                 if self.active_question else None)
        if check is None:
            return self.control(event, "abstain", "modeled_checks_exhausted")
        self.attempted.add(check.signature)
        self.in_flight = check
        event.update(decision="continue", executed_action=check.tool,
                     selected_role=check.role, selected_arguments=check.arguments)
        if self.investigation.considered_actions:
            event["considered_actions"] = self.investigation.considered_actions
        return check.tool, check.arguments

    @staticmethod
    def control(event, decision, reason):
        event.update(decision=decision, reason=reason, executed_action=None)
        return INTERNAL, {"reason": reason}

    def after_action(self, state, step):
        event = self.timeline[-1]
        if step.action_name == INTERNAL:
            if event["decision"] != "continue":
                self.terminal = event["decision"]
                state.finished = True
                state.stop_reason = self.terminal
            return replace(step, action_type="internal", observation=event["reason"])
        if self.in_flight is not None:
            raw = step.observation or ""
            status = response_status(raw) if not step.error else "error"
            prior = set(self.investigation.facts)
            if status == "observed":
                self.investigation.observe(self.in_flight, raw, step.step_id)
            event.update(response_status=status, response_sha256=sha(raw.encode()),
                         new_facts=sorted(set(self.investigation.facts) - prior),
                         review_after=self.investigation.review())
        elif step.action_type == "submit" and not step.error and step.final_answer:
            self.terminal = "accept"
        return step


class ToolBridge:
    """Route controller events locally and normal actions to the native ToolExecutor."""

    def __init__(self, registry, controller):
        self.registry = registry
        self.native = ToolExecutor(registry)
        self.controller = controller
        self.calls = []
        self.calls_after_terminal = 0

    def execute(self, action_name, arguments):
        if self.controller.terminal:
            self.calls_after_terminal += 1
            raise RuntimeError("Attempted a tool call after the controller terminal")
        if action_name == INTERNAL:
            return {"observation": None, "error": None, "latency": None}
        schema = self.registry[action_name].args_schema
        if set(arguments) - set(schema.model_fields):
            raise ValueError(f"Unknown arguments for {action_name}")
        schema.model_validate(arguments, strict=True)
        result = self.native.execute(action_name, arguments)
        self.calls.append({"tool": action_name, "arguments": arguments, "error": result["error"]})
        return result
