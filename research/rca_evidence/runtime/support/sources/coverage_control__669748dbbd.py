"""Scoped discovery and reference recovery for the v2.6 regression."""

import re

from controller import AdmissionInvestigation, Check
from live_control import LiveControl, TOOL_LIMIT
from prefixes import candidate
from run_pilot import decode_log, rows
from run_stopping import convert_payload, encode, parse
from run_summary_regression import (
    SummaryMismatch, account_evidence, affected_workload, need, observation, request_binding, selector_evidence, text,
)
from runtime.core import OutputParser
from audit_attribution import frontend_entries

NAME_FAILURE = re.compile(r"\bUnableToConnect on ([a-z0-9](?:[a-z0-9-]*[a-z0-9])?):(\d{1,5})(?=$|[/\s,])", re.I)


def named_request(case, workload):
    ev = observation(case, "E3")
    namespace = case["public"]["namespace"]
    need(ev.get("destination_kind") == "recorded_service_name", "link_kind_unverified")
    need(ev.get("resolved_service") == workload and ev.get("service_namespace") == namespace
         and ev.get("service_table_name") == workload, "request_service_mismatch")
    host, _, port = text(ev, "destination").rpartition(":")
    need(host == workload and port.isascii() and port.isdigit()
         and ev.get("service_table_tcp_port") == int(port) and 1 <= int(port) <= 65535,
         "service_name_or_port_unverified")
    need(ev.get("failure") == "connection failed" and len(ev.get("tools", [])) == 2,
         "request_failure_not_bound")
    return (f"The {text(ev, 'source_service')} request {text(ev, 'request_id')} at {text(ev, 'timestamp')} "
            f"recorded a connection failure to {host}:{port}. The captured {namespace} Service table "
            "lists that Service name and TCP port [E3].")


def verified_payload(case, draft):
    """Compile references from actual verified conditions, while preserving the draft."""
    candidates = {item["id"]: item for item in case["candidates"]}
    top = candidates[draft["ranked_ids"][0]]
    eligible = [c for c in candidates.values() if c["local"] and c["association"] and not c["competition"]]
    need(draft["action"] == "submit" and eligible == [top], "top_not_uniquely_eligible")
    one, two = (observation(case, ref) for ref in ("E1", "E2"))
    ns, workload = affected_workload(case, top, one, two)
    proof = ["E1", "E2", "E3"]
    if top["mechanism"] == "service_selector_mismatch":
        local = selector_evidence(one, two, workload)
    elif top["mechanism"] == "missing_service_account":
        local = account_evidence(case, one, two, ns, workload)
        proof.append("E4")
    else:
        raise SummaryMismatch("summary_template_unavailable")
    three = observation(case, "E3")
    linked = named_request(case, workload) if three.get("destination_kind") == "recorded_service_name" else request_binding(
        case, workload
    )
    payload = convert_payload(candidates, draft)
    payload["key_evidence_summary"] = f"Captured snapshot in namespace {ns}, Service {workload}. {local} {linked}"
    need(OutputParser.validate_submit_payload(payload) is None, "native_format_invalid")
    missing = [item for item in proof if item not in draft["evidence_refs"]]
    return payload, proof, missing


class CoverageControl(LiveControl):
    def __init__(self, public):
        super().__init__(public)
        self.discovery = {}

    def available(self):
        if len(self.attempted) >= TOOL_LIMIT:
            return {}
        if "services" not in self.stage:
            return super().available()
        if self.workload and self.workload in self.links:
            return super().available()
        if not self.workload:
            if not self.links:
                for log in ("GetRecentLogs", "GetErrorLogs"):
                    action = self.log_check(log)
                    if action.signature not in self.attempted:
                        return {"locate_failure_destination": action}
            if (self.links or self.discovery) and "endpoints" not in self.stage:
                return {"check_candidate_service_endpoints": self.listing("endpoints", "endpoints")}
            resolved = {name for name in self.links if self.endpoints.get(name) == "<none>"}
            choices = resolved or set(self.discovery)
            if choices:
                return {f"inspect_workload_{name}": self.described("initial_deployment", "deployment", name)
                        for name in sorted(choices)}
            fallback = self.listing("discover_deployment_readiness", "deployments")
            if fallback.signature not in self.attempted:
                return {"discover_workloads_with_missing_ready_replicas": fallback}
            return {}
        if self.task is None:
            return {}
        upcoming = self.task.next_check(self.attempted, TOOL_LIMIT - len(self.attempted))
        if upcoming:
            return {f"verify_{upcoming.role}": upcoming}
        if isinstance(self.task, AdmissionInvestigation) and self.task.value("rejections", {}).get("account"):
            action = self.listing("account_list", "serviceaccounts")
            if action.signature not in self.attempted:
                return {"check_current_account_presence": action}
        if "bundle" not in self.stage:
            return {"bind_service_to_workload": Check("bundle", "GetAppYAML", {"app_name": self.workload})}
        return {}

    def observe(self, check, raw, ref):
        if check.role == "discover_deployment_readiness":
            self.stage[check.role] = ref
            known = set().union(*self.services.values())
            deployments = rows(raw, ["NAME", "READY"])
            for name, fields in deployments.items():
                if name in known and len(fields) > 1 and re.fullmatch(r"0/[1-9]\d*", fields[1]):
                    self.discovery[name] = {"source": "deployment_zero_ready", "ready": fields[1], "reference": ref}
            return
        super().observe(check, raw, ref)
        if check.role not in ("GetRecentLogs", "GetErrorLogs"):
            return
        for event in frontend_entries(decode_log(raw)):
            error = event.get("error")
            match = NAME_FAILURE.search(error) if isinstance(error, str) else None
            if not match or not (event.get("http.req.id") and event.get("timestamp")):
                continue
            name, port = match.groups()
            matches = {(ip, p) for (ip, p), names in self.services.items() if p == port and name in names}
            if len(matches) != 1:
                continue
            self.links.setdefault(name, {"destination_kind": "recorded_service_name", "source_service": "frontend",
                "request_id": event["http.req.id"], "timestamp": event["timestamp"], "resolved_service": name,
                "service_namespace": self.ns, "destination": f"{name}:{port}", "failure": "connection failed",
                "service_table_name": name, "service_table_tcp_port": int(port), "tools": [self.stage["services"], ref]})
            self.discovery.setdefault(name, {"source": "failed_service_name_in_log", "port": int(port), "reference": ref})

    def compact_context(self):
        return super().compact_context() | {"discovery_candidates": self.discovery}

    def terminal_case(self):
        base = super().terminal_case()
        if base is not None or not isinstance(self.task, AdmissionInvestigation) or not self.workload:
            return base
        task, work = self.task, self.workload
        rejects = task.value("rejections", {})
        account = bool(rejects.get("account") and self.account_event)
        quota = task.review()["quota_constraint_now"]
        competing = bool(account and rejects.get("quota"))
        observed = {"E1": {"namespace": self.ns, "controlled_deployment": work,
                            "bound_replicaset": rejects.get("replica"),
                            "matching_account_rejection": self.account_event, "quota_rejection": rejects.get("quota"),
                            "current_quota": task.value("quota_now"), "cpu_request": rejects.get("request")},
                    "E2": {"endpoints": self.endpoints.get(work), "current_replicas": rejects.get("replicas"),
                           "app_bundle_ref": self.bundle_ref},
                    "E3": {"incident_request_binding": "unverified",
                           "discovery_method": self.discovery.get(work)},
                    "E4": {"account_present_in_current_list": self.account_present,
                           "time_views": task.value("cross_view")}}
        return {"public": self.public, "observations": observed, "candidates": [
            candidate("quota", f"namespace/{self.ns}", "namespace_cpu_quota_exceeded", "CPU quota blocks creation",
                      quota, False, competing, local_refs=("E1",), association_refs=("E2", "E3")),
            candidate("account", f"app/{work}", "missing_service_account", "Referenced service account blocks creation",
                      account, False, competing, local_refs=("E1",), association_refs=("E2", "E3")),
            candidate("network", f"app/{work}", "service_network_reachability", "Other reachability failure"),
        ]}

    def before_action(self, state, name, body):
        if self.offers or self.final_case is None or name != "PilotProposal":
            return super().before_action(state, name, body)
        proposal = parse(encode(body), self.final_case)
        if proposal is None:
            return super().before_action(state, name, body)
        try:
            payload, proof, attached = verified_payload(self.final_case, proposal)
        except SummaryMismatch as error:
            action = super().before_action(state, name, body)
            self.timeline[-1]["summary_verification_failure"] = str(error)
            return action
        if self.draft is None:
            self.draft = proposal
        self.timeline.append({"step": state.current_step + 1, "model_action": name, "model_fields": body,
                              "decision": "accept", "verified_top": proposal["ranked_ids"][0],
                              "model_refs": proposal["evidence_refs"], "formal_refs": proof,
                              "references_attached": attached, "candidate_revision_used": self.review_feedback is not None})
        return "Submit", payload
