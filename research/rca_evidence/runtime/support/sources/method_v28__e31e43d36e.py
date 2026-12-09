"""Use normalized evidence and independent incident binding in the native loop."""

from audit_attribution import TCP_REFUSAL, frontend_entries
from controller import AdmissionInvestigation, Check, SelectorInvestigation
from coverage_control import NAME_FAILURE
from evidence_v28 import (
    availability_alerts, endpoint_rows, event_time, listening_ports, pod_observations,
    reported_failure, resolve_attempt, upstream_services,
)
from live_control import TOOL_LIMIT
from mechanism_evidence import cpu_quantity
from method_v27 import MechanismControl
from run_pilot import decode_log
from run_summary_regression import SummaryMismatch, affected_workload, selector_evidence


class EvidenceControl(MechanismControl):
    def __init__(self, public):
        super().__init__(public)
        self.upstreams = []
        self.creation_events = None

    def available(self):
        plans = super().available()
        remaining = TOOL_LIMIT - len(self.attempted)
        if remaining <= 0 or (self.workload and self.workload in self.links):
            return plans
        # Finish existing local verification before adding an association query.
        if any(check.role != "bundle" for check in plans.values()):
            return plans
        alerts = Check("availability_alerts", "GetAlerts", {})
        if alerts.signature not in self.attempted and remaining > int(bool(plans)):
            return {"find_availability_observation": alerts}
        if plans or not self.workload:
            return plans
        known = set().union(*self.services.values())
        callers = [Check("upstream_failure_log", "GetErrorLogs", {"namespace": self.ns, "service_name": name})
                   for name in self.upstreams if name in known]
        available = {f"verify_failed_upstream_{c.arguments['service_name']}": c
                     for c in callers if c.signature not in self.attempted}
        if available:
            return available
        topology = Check("upstream_topology", "GetServiceDependencies", {"service_name": self.workload})
        if remaining > 1 and topology.signature not in self.attempted:
            return {"find_observed_upstream": topology}
        return plans

    def observe(self, check, raw, ref):
        if check.role == "endpoints":
            self.stage[check.role] = ref
            self.endpoints = endpoint_rows(raw, self.ns)
            return
        if check.role == "runtime_listener":
            self.stage[check.role] = ref
            self.listeners = listening_ports(raw)
            return
        if check.role == "availability_alerts":
            self.stage[check.role] = ref
            known = set().union(*self.services.values())
            for name, proof in availability_alerts(raw, self.ns, ref, self.public).items():
                if name in known:
                    self.links.setdefault(name, proof)
                    self.discovery.setdefault(name, {"source": "availability_alert", "reference": ref})
            return
        if check.role == "upstream_topology":
            self.stage[check.role] = ref
            self.upstreams = upstream_services(raw, self.workload)
            return
        if check.role == "upstream_failure_log":
            self.stage[check.role] = ref
            self.observe_upstream(raw, check.arguments["service_name"], ref)
            return
        super().observe(check, raw, ref)
        if check.role == "services":
            known = set().union(*self.services.values())
            proof = reported_failure(self.public, self.ns, known)
            if proof:
                self.links[proof["resolved_service"]] = proof
        elif check.role == "pod_detail" and isinstance(self.task, SelectorInvestigation):
            replica = self.task.value("replica", {}).get("name")
            if replica:
                self.pod_signals = pod_observations(raw, self.ns, check.arguments["name"], replica)
        elif check.role == "cross_view" and isinstance(self.task, AdmissionInvestigation):
            self.creation_events = raw

    def observe_upstream(self, raw, caller, ref):
        if caller not in self.upstreams:
            return
        for event in frontend_entries(decode_log(raw)):
            error = event.get("error")
            if not (isinstance(error, str) and event.get("http.req.id") and event_time(event.get("timestamp"))):
                continue
            numeric = TCP_REFUSAL.search(error)
            named = NAME_FAILURE.search(error) if not numeric else None
            if numeric:
                owners = self.services.get(numeric.groups(), set())
                matched = owners == {self.workload}
                destination = ":".join(numeric.groups())
            elif named:
                host, port = named.groups()
                mapped = {(ip, p) for (ip, p), names in self.services.items() if p == port and host in names}
                matched = host == self.workload and len(mapped) == 1
                destination = f"{host}:{port}"
            else:
                continue
            if matched:
                self.links[self.workload] = {"destination_kind": "upstream_failure", "resolved_service": self.workload,
                    "service_namespace": self.ns, "caller": caller, "request_id": event["http.req.id"],
                    "timestamp": event["timestamp"], "destination": destination,
                    "tools": [self.stage["services"], self.stage["upstream_topology"], ref]}
                return

    def linked_request(self, evidence):
        row = evidence.get("E3") or {}
        kind = row.get("destination_kind")
        if kind not in ("availability_alert", "reported_failure", "upstream_failure"):
            return super().linked_request(evidence)
        if (not self.bundle_ref or row != self.links.get(self.workload)
                or row.get("resolved_service") != self.workload or row.get("service_namespace") != self.ns
                or not event_time(row.get("timestamp"))):
            return None
        if kind == "availability_alert":
            return (f"An active availability alert {row['alert']} identifies Service {self.workload} "
                    f"in namespace {self.ns} at {row['timestamp']} [E3].")
        if kind == "reported_failure":
            return (f"{row['report_kind']} {row['report_ref']} records an observed failure for Service "
                    f"{self.workload} in namespace {self.ns} at {row['timestamp']} [E3].")
        return (f"Verified upstream service {row['caller']} recorded failed request {row['request_id']} to "
                f"{row['destination']} at {row['timestamp']}, bound to {self.workload} in the Service table [E3].")

    def pod_case(self):
        case = super().pod_case()
        if case and self.links.get(self.workload, {}).get("destination_kind") in (
            "availability_alert", "reported_failure", "upstream_failure"
        ):
            selector = next((c for c in case["candidates"] if c["id"] == "selector"), None)
            link = self.linked_request(case["observations"])
            if selector and selector["local"] and selector["association"] and not selector["competition"] and link:
                one, two = (case["observations"][key] for key in ("E1", "E2"))
                try:
                    namespace, workload = affected_workload(case, selector, one, two)
                    proof = selector_evidence(one, two, workload)
                except SummaryMismatch:
                    return case
                self.proof_summaries["selector"] = (
                    f"Captured snapshot in namespace {namespace}, Service {workload}. {proof} {link}",
                    ("E1", "E2", "E3"),
                )
        return case

    def admission_case(self):
        case = super().admission_case()
        facts = case["observations"]
        one, two, four = (facts[key] for key in ("E1", "E2", "E4"))
        if not (self.creation_events and four["observed_material_competition"] and not self.other_rejections):
            return case
        target = self.public.get("incident_observation") or {}
        if not isinstance(target, dict) or target.get("service") != self.workload:
            return case
        resolution = resolve_attempt(self.creation_events, self.public, self.ns, one["bound_replicaset"],
                                     one["referenced_service_account"])
        if not resolution:
            return case
        identifier = resolution["candidate"]
        chosen = next(c for c in case["candidates"] if c["id"] == identifier)
        facts["E4"]["scoped_attempt_resolution"] = resolution | {"tool_ref": self.stage["cross_view"]}
        if identifier == "quota":
            event = resolution["quota_event"]
            if (one["quota_rejection"] or {}).get("name") != event["quota"]:
                return case
            if resolution["scope"] == "current_blocker":
                cap = one["verified_quota_arithmetic"]
                if not cap or cpu_quantity(cap["request"]) != cpu_quantity(event["request"]):
                    return case
                details = (f"Current CPU quota {cap['quota']} blocks Pod creation. Used {cap['used']} plus "
                           f"request {cap['request']} exceeds {cap['hard']} [E1]")
            else:
                details = (f"At the identified attempt, CPU quota {event['quota']} denied Pod creation. "
                           f"Used {event['used']} plus request {event['request']} exceeded {event['hard']} [E4]")
        else:
            if not one["matching_account_rejection"]:
                return case
            details = f"The identified attempt names missing ServiceAccount {self.ns}/{one['referenced_service_account']} [E4]"
        link = self.linked_request(facts)
        if not chosen["association"] or not link:
            return case
        chosen["local"] = True
        chosen["competition"] = False
        self.proof_summaries[identifier] = (
            f"Captured snapshot in namespace {self.ns}, workload {self.workload}. {details}. "
            f"The bound ReplicaSet reports {two['current_replicas']} [E2]. "
            f"The sourced record for attempt {resolution['attempt_id']} supports {identifier} in the "
            f"{resolution['scope']} scope [E4]. {link}",
            ("E1", "E2", "E3", "E4"),
        )
        return case
