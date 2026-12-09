"""Extend the v2.6 controller using observed mechanisms, independent of case identity."""

from controller import AdmissionInvestigation, Check, SelectorInvestigation, ToolBridge
from coverage_control import CoverageControl, named_request, verified_payload
from live_control import TOOL_LIMIT
from mechanism_evidence import (
    ACCOUNT, AFFINITY, IMAGE_DNS, PROBE, QUOTA, affinity_evidence, cluster_snapshot, deployment_affinity,
    deployment_counts, listening_ports, observed_conflict, parsed_pod, probe_evidence, quota_evidence, replica_counts,
)
from prefixes import candidate
from run_stopping import convert_payload
from run_summary_regression import SummaryMismatch, need, request_binding
from runtime.core import OutputParser


class ScopedToolBridge(ToolBridge):
    """Permit native no-argument tools without guessing a schema."""

    def execute(self, action_name, arguments):
        wrapper = self.registry.get(action_name)
        if wrapper is None or wrapper.args_schema is not None:
            return super().execute(action_name, arguments)
        if self.controller.terminal:
            self.calls_after_terminal += 1
            raise RuntimeError("Attempted a tool call after the controller terminal")
        if arguments:
            raise ValueError(f"{action_name} does not take arguments")
        result = self.native.execute(action_name, arguments)
        self.calls.append({"tool": action_name, "arguments": arguments, "error": result["error"]})
        return result


def parse_proposal(body, case):
    if set(body) != {"action", "ranked_ids", "evidence_refs", "reason"}:
        return None
    ids, refs = body["ranked_ids"], body["evidence_refs"]
    allowed = {item["id"] for item in case["candidates"]}
    if (body["action"] not in ("submit", "abstain") or not isinstance(ids, list) or not isinstance(refs, list)
            or not isinstance(body["reason"], str) or not body["reason"].strip()
            or not all(isinstance(item, str) for item in ids + refs)):
        return None
    if len(ids) != 3 or len(set(ids)) != 3 or not set(ids) <= allowed:
        return None
    if len(refs) != len(set(refs)) or not set(refs) <= set(case["observations"]):
        return None
    return body


class MechanismControl(CoverageControl):
    def __init__(self, public):
        super().__init__(public)
        self.pod_signals = None
        self.listeners = []
        self.affinity = None
        self.nodes = None
        self.proof_summaries = {}

    def available(self):
        plans = super().available()
        # Nonempty endpoints restrict selector explanations, but still allow investigating an observed failed target.
        if (not self.workload and self.links and "endpoints" in self.stage
                and len(self.attempted) < TOOL_LIMIT
                and not any(check.role == "initial_deployment" for check in plans.values())):
            return {f"inspect_workload_{name}": self.described("initial_deployment", "deployment", name)
                    for name in sorted(self.links)}
        if self.pod_signals is None or len(self.attempted) >= TOOL_LIMIT:
            return plans
        followups = {}
        if self.pod_signals["failed_liveness_ports"]:
            log = Check("runtime_listener", "GetRecentLogs", {"namespace": self.ns, "service_name": self.workload})
            if log.signature not in self.attempted:
                followups["verify_application_listener"] = log
        if self.pod_signals["affinity_rejections"] and self.affinity:
            cluster = Check("node_affinity_conditions", "GetClusterConfiguration", {})
            if cluster.signature not in self.attempted:
                followups["verify_nodes_against_required_affinity"] = cluster
        return followups | plans

    def observe(self, check, raw, ref):
        if check.role == "runtime_listener":
            self.stage[check.role] = ref
            self.listeners = listening_ports(raw)
            return
        if check.role == "node_affinity_conditions":
            self.stage[check.role] = ref
            self.nodes = cluster_snapshot(raw)
            return
        super().observe(check, raw, ref)
        if check.role == "pod_detail" and isinstance(self.task, SelectorInvestigation):
            replica = self.task.value("replica", {}).get("name")
            if replica:
                self.pod_signals = parsed_pod(raw, self.ns, check.arguments["name"], replica)
        elif check.role == "bundle":
            self.affinity = deployment_affinity(raw, self.ns, self.workload)

    def compact_context(self):
        return super().compact_context() | {"pod_signals": self.pod_signals,
            "listener_ports_from_logs": self.listeners,
            "declared_required_node_affinity": self.affinity,
            "node_label_check_completed": self.nodes is not None}

    def build(self, state):
        prompt = super().build(state)
        return prompt.replace("Rank all three given candidate IDs, even if abstaining.",
                              "Choose exactly three distinct candidate IDs to rank, even if abstaining.")

    def linked_request(self, evidence):
        if not self.workload or not self.bundle_ref or self.workload not in self.links:
            return None
        case = {"public": self.public, "observations": evidence}
        try:
            return (named_request(case, self.workload) if evidence["E3"].get("destination_kind") == "recorded_service_name"
                    else request_binding(case, self.workload))
        except SummaryMismatch:
            return None

    def admission_case(self):
        work, task = self.workload, self.task
        dep = task.value("deployment", {})
        rejected = task.value("rejections", {})
        current_quota = task.value("quota_now")
        counts = replica_counts(rejected.get("replicas"))
        deployed = deployment_counts(dep.get("replicas"))
        scope_matches = bool(counts and counts[0] == 0 < counts[1] and deployed == (counts[1], 0, 0)
                             and dep.get("replica") == rejected.get("replica")
                             and dep.get("old_replicas") == "<none>"
                             and self.endpoints.get(work) == "<none>")
        cap = quota_evidence(rejected, current_quota, dep)
        has_account_event = bool(self.account_event and rejected.get("account"))
        competition = observed_conflict(rejected, self.account_event, self.other_rejections)
        observations = {
            "E1": {"namespace": self.ns, "controlled_deployment": work, "bound_replicaset": rejected.get("replica"),
                   "referenced_service_account": rejected.get("account"), "matching_account_rejection": self.account_event,
                   "quota_rejection": rejected.get("quota"), "current_quota": current_quota,
                   "verified_quota_arithmetic": cap},
            "E2": {"endpoints": self.endpoints.get(work), "current_replicas": rejected.get("replicas"),
                   "app_bundle_ref": self.bundle_ref},
            "E3": self.links.get(work, {"incident_request_binding": "unverified"}),
            "E4": {"account_present_in_current_list": self.account_present, "time_views": task.value("cross_view"),
                   "observed_material_competition": competition},
        }
        link = self.linked_request(observations) if scope_matches else None
        account_current = has_account_event and self.account_present is False
        obj = f"app/{work}"
        options = [
            candidate("quota", f"namespace/{self.ns}", QUOTA, "CPU quota blocks Pod creation",
                      bool(cap), bool(link), competition, local_refs=("E1",), association_refs=("E2", "E3")),
            candidate("account", obj, ACCOUNT, "Referenced ServiceAccount blocks Pod creation",
                      account_current, bool(link), competition, local_refs=("E1", "E4"), association_refs=("E2", "E3")),
            candidate("network", obj, "service_network_reachability", "Other network reachability failure"),
        ]
        prefix = f"Captured snapshot in namespace {self.ns}, workload {work}."
        if cap and link and not competition:
            self.proof_summaries["quota"] = (
                f"{prefix} ReplicaSet {rejected['replica']} recorded a denied creation naming "
                f"ResourceQuota {cap['quota']}. Current CPU {cap['used']} plus request {cap['request']} "
                f"exceeds hard limit {cap['hard']} [E1]. There are {counts[0]} current of {counts[1]} desired "
                f"replicas, and the Service endpoint row is empty [E2]. {link}",
                ("E1", "E2", "E3"),
            )
        if account_current and link and not competition:
            self.proof_summaries["account"] = (
                f"{prefix} ReplicaSet {rejected['replica']} recorded a denial naming the missing ServiceAccount "
                f"{self.ns}/{rejected['account']} [E1]. The account list does not contain that account [E4]. "
                f"There are {counts[0]} current of {counts[1]} desired replicas and the Service endpoint row "
                f"is empty [E2]. {link}",
                ("E1", "E2", "E3", "E4"),
            )
        return {"public": self.public, "observations": observations, "candidates": options}

    def pod_case(self):
        case = super().terminal_case()
        if self.pod_signals is None:
            return case
        work, task = self.workload, self.task
        dep = task.value("deployment", {})
        deployed = dep.get("replicas")
        if case is None:
            obj = f"app/{work}"
            candidates = [
                candidate("selector", obj, "service_selector_mismatch", "Service selector excludes backend"),
                candidate("port", obj, "service_port_mapping", "Service port mapping mismatch"),
                candidate("network", obj, "service_network_reachability", "Other network failure"),
            ]
            case = {"public": self.public, "candidates": candidates, "observations": {
                "E1": {"namespace": self.ns, "pod": self.pod_signals["pod"]},
                "E2": {"current_deployment_replicas": deployed, "app_bundle_ref": self.bundle_ref,
                       "endpoints": self.endpoints.get(work)},
                "E3": {"incident_request_binding": "unverified"},
            }}
        pod = self.pod_signals
        probe = probe_evidence(pod, self.listeners, deployed)
        affinity = affinity_evidence(pod, self.affinity, self.nodes)
        dns = pod["dns_pull_hosts"]
        obs = case["observations"]
        obs["E4"] = {"observed_pod": pod, "probe_proof": probe, "scheduler_proof": affinity,
                     "runtime_listener_ports": self.listeners, "declared_required_affinity": self.affinity,
                     "tool_steps": {key: self.stage[key] for key in
                         ("pod_detail", "runtime_listener", "bundle", "node_affinity_conditions") if key in self.stage}}
        counts = deployment_counts(deployed)
        # This proof scope uses a single actual backend, and does not generalize logs or a Pod event to a replica set.
        scoped = bool(counts and counts == (1, 1, 0) and len(task.value("pod_candidates", [])) == 1)
        link = self.linked_request(obs) if scoped else None
        raw_signals = {"probe": bool(pod["failed_liveness_ports"]), "affinity": bool(pod["affinity_rejections"]),
                       "image_dns": bool(dns)}
        actual_mechanisms = sum(bool(c["local"]) for c in case["candidates"]) + sum(raw_signals.values())
        competition = actual_mechanisms > 1
        if competition:
            for existing in case["candidates"]:
                if existing["local"]:
                    existing["competition"] = True
        definitions = [
            ("probe", PROBE, "The liveness probe uses the wrong port", probe),
            ("affinity", AFFINITY, "Required node affinity excludes the currently schedulable nodes", affinity),
            ("image_dns", IMAGE_DNS, "The image registry hostname cannot be resolved", dns),
        ]
        for identifier, mechanism, description, local in definitions:
            if not raw_signals[identifier]:
                continue
            case["candidates"].append(candidate(identifier, f"app/{work}", mechanism, description,
                                                bool(local), bool(link), competition,
                                                local_refs=("E4",), association_refs=("E2", "E3")))
            if local and link and not competition:
                details = self.pod_claim(identifier, local)
                self.proof_summaries[identifier] = (
                    f"Captured snapshot in namespace {self.ns}, workload {work}. Verified Pod {pod['pod']} "
                    f"belongs to ReplicaSet {pod['replica']}. {details} [E4]. The scoped Deployment "
                    f"has one actual backend and zero available replicas [E2]. {link}",
                    ("E2", "E3", "E4"),
                )
        return case

    @staticmethod
    def pod_claim(identifier, proof):
        if identifier == "probe":
            return (f"The liveness probe failing at port {proof['probe_port']} differs from the one observed "
                    f"application listener on {proof['listener_port']}")
        if identifier == "affinity":
            return (f"The pending Pod's scheduler reported {proof['observed_rejected_count']} affinity "
                    "rejections. The Deployment's required affinity excludes all checked schedulable nodes")
        return f"The image pull failed DNS resolution for the recorded registry host {', '.join(proof)}"

    def terminal_case(self):
        self.proof_summaries = {}
        if isinstance(self.task, AdmissionInvestigation):
            return self.admission_case()
        if isinstance(self.task, SelectorInvestigation):
            return self.pod_case()
        return super().terminal_case()

    def before_action(self, state, name, body):
        if self.offers or self.final_case is None or name == "PilotFailure":
            return super().before_action(state, name, body)
        event = {"step": state.current_step + 1, "model_action": name, "model_fields": body}
        self.timeline.append(event)
        self.in_flight = None
        draft = parse_proposal(body, self.final_case) if name == "PilotProposal" else None
        if draft is None:
            return self.bad_format(event, "invalid_diagnosis_draft")
        if self.draft is None:
            self.draft = draft
        by_id = {item["id"]: item for item in self.final_case["candidates"]}
        top = by_id[draft["ranked_ids"][0]]
        eligible = [c for c in by_id.values() if c["local"] and c["association"] and not c["competition"]]
        if draft["action"] == "submit" and eligible == [top]:
            try:
                if top["id"] in self.proof_summaries:
                    summary, refs = self.proof_summaries[top["id"]]
                    payload = convert_payload(by_id, draft)
                    payload["key_evidence_summary"] = summary
                    need(OutputParser.validate_submit_payload(payload) is None, "native_format_invalid")
                else:
                    payload, refs, _ = verified_payload(self.final_case, draft)
            except SummaryMismatch as exc:
                event["summary_verification_failure"] = str(exc)
            else:
                event.update(decision="accept", verified_top=top["id"], model_refs=draft["evidence_refs"],
                             formal_refs=refs, references_attached=[r for r in refs if r not in draft["evidence_refs"]])
                return "Submit", payload
        if len(eligible) == 1 and self.review_feedback is None:
            self.review_feedback = {"original_draft": draft, "verified_candidate": eligible[0]["id"],
                                    "known_predicates": self.final_case["observations"], "scope": "captured snapshot"}
            return self.control(event, "continue", "bounded_candidate_revision")
        reason = ("unresolved_scope_competition" if top["competition"] else
                  "incident_binding_unverified" if top["local"] and not top["association"] else
                  event.get("summary_verification_failure", "no_eligible_submission_after_review"))
        return self.control(event, "abstain", reason)
