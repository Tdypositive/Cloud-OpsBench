"""Cold-start CDEA and ASRS for the two scoped Boutique pilot mechanisms."""

import json
import re
from dataclasses import replace

from audit_attribution import TCP_REFUSAL, application_bundle, frontend_entries
from controller import INTERNAL, AdmissionInvestigation, Check, Investigation, SelectorInvestigation
from harness.hooks import HarnessHooks
from prefixes import candidate
from run_pilot import MISSING_ACCOUNT, decode_log, response_status, rows, sha
from run_stopping import convert_payload, encode, parse, prompt as stopping_prompt
from run_summary_regression import SummaryMismatch, verified_summary
from runtime.core import OutputParser

TOOL_LIMIT = 11


class LiveControl(HarnessHooks):
    def __init__(self, public):
        self.public = dict(public)
        self.ns = public["namespace"]
        self.terminal = None
        self.attempted = set()
        self.stage = {}
        self.timeline = []
        self.services = {}
        self.links = {}
        self.endpoints = {}
        self.task = None
        self.workload = None
        self.bundle_ref = None
        self.account_present = None
        self.account_event = None
        self.other_rejections = False
        self.offers = {}
        self.in_flight = None
        self.final_case = None
        self.draft = None
        self.review_feedback = None
        self.format_attempt = False

    def listing(self, role, kind):
        return Check(role, "GetResources", {"resource_type": kind, "namespace": self.ns})

    def described(self, role, kind, name):
        return Check(role, "DescribeResource", {"resource_type": kind, "name": name, "namespace": self.ns})

    def log_check(self, name):
        return Check(name, name, {"namespace": self.ns, "service_name": "frontend"})

    def available(self):
        if len(self.attempted) >= TOOL_LIMIT:
            return {}
        if "services" not in self.stage:
            return {"map_service_addresses": self.listing("services", "services")}
        if not self.links:
            for name in ("GetRecentLogs", "GetErrorLogs"):
                check = self.log_check(name)
                if check.signature not in self.attempted:
                    return {"locate_failure_destination": check}
            return {}
        if "endpoints" not in self.stage:
            return {"check_resolved_service_endpoints": self.listing("endpoints", "endpoints")}
        if not self.workload:
            return {f"inspect_workload_{name}": self.described("initial_deployment", "deployment", name)
                    for name in sorted(self.links) if self.endpoints.get(name) == "<none>"}
        if self.task is None:
            return {}
        next_check = self.task.next_check(self.attempted, TOOL_LIMIT - len(self.attempted))
        if next_check:
            return {f"verify_{next_check.role}": next_check}
        if isinstance(self.task, AdmissionInvestigation) and self.task.value("rejections", {}).get("account"):
            check = self.listing("account_list", "serviceaccounts")
            if check.signature not in self.attempted:
                return {"check_current_account_presence": check}
        if "bundle" not in self.stage:
            return {"bind_service_to_workload": Check("bundle", "GetAppYAML", {"app_name": self.workload})}
        return {}

    def compact_context(self):
        return {"public": self.public, "scope": "customer-visible failure in the captured snapshot",
                "verified_request_links": self.links, "observed_empty_endpoints": sorted(
                    name for name, value in self.endpoints.items() if value == "<none>"),
                "selected_workload": self.workload, "facts": self.task.facts if self.task else {},
                "failed_tool_roles": [e["role"] for e in self.timeline if e.get("result_status") == "unknown"],
                "tool_budget_left": TOOL_LIMIT - len(self.attempted)}

    def build(self, _state):
        self.offers = {key: val for key, val in self.available().items() if val.signature not in self.attempted}
        self.final_case = None
        if self.offers:
            body = self.compact_context()
            body["available_questions"] = {key: {"native_tool": value.tool, "parameters": value.arguments}
                                           for key, value in self.offers.items()}
            return ("You are investigating a public microservice incident using only the observed state. "
                    "Choose one of the available unresolved questions. Return only a JSON object "
                    '{"action":"investigate","question":"an exact available question ID","reason":"brief reason"}. '
                    "Never invent object names or answers.\n" + encode(body))
        self.final_case = self.terminal_case()
        if not self.final_case:
            return ('The scoped investigation has no sufficiently bound target. Return only a JSON object '
                    '{"action":"abstain","reason":"why the outcome is unresolved"}.\n' + encode(self.compact_context()))
        content = stopping_prompt(self.final_case)
        if self.review_feedback:
            content += "\nYou have one bounded review of the prior draft.\n" + encode(self.review_feedback)
        return content

    def before_action(self, state, name, body):
        event = {"step": state.current_step + 1, "model_action": name, "model_fields": body}
        self.timeline.append(event)
        self.in_flight = None
        if name == "PilotFailure":
            return self.control(event, "run_failure", body.get("reason", "model_request_failed"))
        if self.offers:
            chosen = self.offers.get(body.get("question")) if name == "PilotInvestigate" else None
            if chosen is None:
                return self.bad_format(event, "invalid_available_question")
            self.in_flight = chosen
            self.attempted.add(chosen.signature)
            event.update(decision="continue", role=chosen.role, executed_tool=chosen.tool, arguments=chosen.arguments)
            return chosen.tool, chosen.arguments
        if not self.final_case:
            return self.control(event, "max_steps" if len(self.attempted) >= TOOL_LIMIT else "abstain",
                                "scoped_evidence_not_available")
        draft = parse(encode(body), self.final_case) if name == "PilotProposal" else None
        if draft is None:
            return self.bad_format(event, "invalid_diagnosis_draft")
        if self.draft is None:
            self.draft = draft
        by_id = {c["id"]: c for c in self.final_case["candidates"]}
        top = by_id[draft["ranked_ids"][0]]
        eligible = [c for c in by_id.values() if c["local"] and c["association"] and not c["competition"]]
        if draft["action"] == "submit" and len(eligible) == 1 and top == eligible[0]:
            try:
                summary = verified_summary(self.final_case, top, draft)
            except SummaryMismatch as exc:
                if self.review_feedback is not None:
                    return self.control(event, "abstain", str(exc))
            else:
                payload = convert_payload(by_id, draft)
                payload["key_evidence_summary"] = summary
                if OutputParser.validate_submit_payload(payload) is None:
                    event.update(decision="accept", verified_top=top["id"], candidate_revision_used=self.review_feedback is not None)
                    return "Submit", payload
        if len(eligible) == 1 and self.review_feedback is None:
            self.review_feedback = {"original_draft": draft, "verified_candidate": eligible[0]["id"],
                                    "known_predicates": self.final_case["observations"], "scope": "captured snapshot"}
            return self.control(event, "continue", "bounded_candidate_revision")
        reason = ("unresolved_scope_competition" if top["competition"]
                  else "no_eligible_submission_after_review")
        return self.control(event, "abstain", reason)

    def bad_format(self, event, reason):
        repair = not self.format_attempt
        self.format_attempt = True
        return self.control(event, "continue" if repair else "format_incomplete", reason)

    @staticmethod
    def control(event, decision, reason):
        event.update(decision=decision, reason=reason)
        return INTERNAL, {"reason": reason}

    def after_action(self, state, step):
        event = self.timeline[-1]
        if step.action_name == INTERNAL:
            if event["decision"] != "continue":
                self.terminal = event["decision"]
                state.finished = True
                state.stop_reason = self.terminal
            return replace(step, action_type="internal", observation=event["reason"])
        if step.action_type == "submit" and not step.error and step.final_answer:
            self.terminal = "accept"
            return step
        if self.in_flight is None:
            return step
        raw = step.observation or ""
        status = response_status(raw) if not step.error else "error"
        event.update(result_status=status, raw_sha256=sha(raw.encode()))
        if status == "observed":
            self.observe(self.in_flight, raw, step.step_id)
        elif self.in_flight.role in {"services", "endpoints", "bundle"}:
            self.stage[self.in_flight.role] = step.step_id
        event["evidence_after"] = self.compact_context()
        return replace(step, observation=json.dumps({"status": status, "reference": step.step_id},
                                                     ensure_ascii=False))

    def observe(self, check, raw, ref):
        role = check.role
        self.stage[role] = ref
        if role == "services":
            for name, parts in rows(raw, ["NAME", "TYPE", "CLUSTER-IP"]).items():
                if len(parts) < 5:
                    continue
                for port in re.findall(r"(?:^|,)(\d+)(?::\d+)?/TCP", parts[4]):
                    self.services.setdefault((parts[2], port), set()).add(name)
        elif role in {"GetRecentLogs", "GetErrorLogs"}:
            for item in frontend_entries(decode_log(raw)):
                message = item.get("error")
                match = TCP_REFUSAL.search(message) if isinstance(message, str) else None
                names = self.services.get(match.groups(), set()) if match else set()
                if len(names) == 1 and item["http.req.id"] and item["timestamp"]:
                    name = next(iter(names))
                    self.links.setdefault(name, {"source_service": "frontend", "request_id": item["http.req.id"],
                        "timestamp": item["timestamp"], "destination": ":".join(match.groups()), "resolved_service": name,
                        "failure": "connection refused", "tools": [self.stage["services"], ref]})
        elif role == "endpoints":
            self.endpoints = {name: fields[1] for name, fields in rows(raw, ["NAME", "ENDPOINTS", "AGE"]).items()
                              if len(fields) > 1}
        elif role == "initial_deployment":
            self.workload = check.arguments["name"]
            discovery = Investigation(self.ns)
            discovery.bind_deployment(raw, self.workload, ref)
            if dep := discovery.value("deployment"):
                self.task = AdmissionInvestigation(self.ns) if dep["failed_create"] else SelectorInvestigation(
                    self.ns, self.workload)
                self.task.facts.update(discovery.facts)
                if isinstance(self.task, AdmissionInvestigation):
                    self.task.put("workload_candidate", self.workload, ref, candidate=True)
        elif role == "bundle":
            self.bundle_ref = application_bundle(lambda *_args, **_kwargs: (raw, ref), self.ns, self.workload)
        elif role == "account_list":
            requested = self.task.value("deployment")["account"]
            table = rows(raw, ["NAME", "SECRETS", "AGE"])
            self.account_present = requested in table if table else None
        else:
            self.task.observe(check, raw, ref)
            if role == "rejections":
                fields = self.task.value("rejections", {})
                account, replica = fields.get("account"), fields.get("replica")
                for line in raw.splitlines():
                    if not re.match(r"\s*Warning\s+FailedCreate\b", line) or f'pods "{replica}-' not in line:
                        continue
                    match = MISSING_ACCOUNT.search(line)
                    if match and match[1] == account and f"{self.ns}/{account}:" in line:
                        self.account_event = line.strip()
                    elif "exceeded quota:" not in line:
                        self.other_rejections = True

    def terminal_case(self):
        if not self.task or not self.workload or self.workload not in self.links:
            return None
        work, task = self.workload, self.task
        obj = f"app/{work}"
        endpoint = self.endpoints.get(work)
        dep = task.value("deployment")
        e3 = self.links[work]
        if isinstance(task, SelectorInvestigation):
            local = task.review()["mechanism"] == "supports"
            linked = bool(self.bundle_ref and endpoint == "<none>" and "1 available" in dep["replicas"])
            observations = {"E1": {"namespace": self.ns, "selector": task.value("selector"),
                "pod": task.value("pod_owner"), "actual_labels": task.value("pod_labels"),
                "owner_from_detail": task.value("replica", {}).get("name")},
                "E2": {"endpoints": endpoint, "current_deployment_replicas": dep["replicas"],
                       "app_bundle_ref": self.bundle_ref}, "E3": e3}
            candidates = [
                candidate("port", obj, "service_port_mapping", "Service port mapping mismatch"),
                candidate("selector", obj, "service_selector_mismatch", "Selector excludes actual backend",
                          local, linked, local_refs=("E1",), association_refs=("E2", "E3")),
                candidate("network", obj, "service_network_reachability", "Other network reachability failure")]
        else:
            rejected = task.value("rejections", {})
            account = bool(rejected.get("account") and self.account_event)
            quota = task.review()["quota_constraint_now"]
            unresolved = bool((account and quota) or self.other_rejections or self.account_present is not False)
            linked = bool(self.bundle_ref and endpoint == "<none>" and rejected.get("replicas") == "0 current / 1 desired")
            observations = {"E1": {"namespace": self.ns, "controlled_deployment": work,
                "bound_replicaset": rejected.get("replica"), "referenced_service_account": rejected.get("account"),
                "matching_account_rejection": self.account_event, "quota_rejection": rejected.get("quota"),
                "current_quota": task.value("quota_now"), "cpu_request": rejected.get("request")},
                "E2": {"endpoints": endpoint, "current_replicas": rejected.get("replicas"),
                       "app_bundle_ref": self.bundle_ref}, "E3": e3,
                "E4": {"account_present_in_current_list": self.account_present, "time_views": task.value("cross_view")}}
            candidates = [
                candidate("quota", f"namespace/{self.ns}", "namespace_cpu_quota_exceeded", "CPU quota blocks creation",
                          quota, linked, unresolved, local_refs=("E1",), association_refs=("E2", "E3")),
                candidate("network", obj, "service_network_reachability", "Other network reachability failure"),
                candidate("account", obj, "missing_service_account", "Referenced service account blocks creation",
                          account, linked, unresolved, local_refs=("E1",), association_refs=("E2", "E3"))]
        return {"public": self.public, "observations": observations, "candidates": candidates}
