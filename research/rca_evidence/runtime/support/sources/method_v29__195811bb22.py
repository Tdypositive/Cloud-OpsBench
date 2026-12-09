"""Reserve calls for association and retain same-view creation chronology."""

import re

from controller import AdmissionInvestigation, Check, SelectorInvestigation
from live_control import TOOL_LIMIT
from mechanism_evidence import deployment_counts
from method_v28 import EvidenceControl


def age_interval(label):
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    if not re.fullmatch(r"(?:\d+[dhms])+", label):
        return None
    parts = re.findall(r"(\d+)([dhms])", label)
    widths = [units[unit] for _, unit in parts]
    if any(a <= b for a, b in zip(widths, widths[1:])):
        return None
    seconds = sum(int(value) * width for (value, _), width in zip(parts, widths))
    return max(0, seconds - widths[-1]), seconds + widths[-1]


def same_view_chronology(raw, namespace, replica, account, quota, ref):
    """A relative ordering in one returned table is not a creation-attempt identity."""
    if not replica or not account or not quota:
        return None
    intervals = {"account": [], "quota": []}
    for line in raw.splitlines():
        parts = line.split(maxsplit=4)
        if len(parts) != 5 or parts[1:4] != ["Warning", "FailedCreate", f"replicaset/{replica}"]:
            continue
        message = parts[4]
        if (f"{namespace}/{account}:" in message and f'serviceaccount "{account}" not found' in message):
            kind = "account"
        elif f"exceeded quota: {quota}," in message and "requests.cpu=" in message:
            kind = "quota"
        else:
            return None
        interval = age_interval(parts[0])
        if interval is None:
            return None
        intervals[kind].append(interval)
    if not all(intervals.values()):
        return None
    # Account events may be aggregated. Only compare the displayed occurrences.
    if min(end for _, end in intervals["quota"]) >= min(start for start, _ in intervals["account"]):
        return None
    return {"ordering": "a_displayed_quota_denial_is_newer_than_displayed_account_denials",
            "reference": ref, "replicaset": replica, "attempt_identity": "unverified"}


class PathControl(EvidenceControl):
    def available(self):
        if len(self.attempted) >= TOOL_LIMIT:
            return {}
        recent, errors = (self.log_check(name) for name in ("GetRecentLogs", "GetErrorLogs"))
        if "services" in self.stage and not self.links:
            if recent.signature not in self.attempted:
                return {"locate_failure_destination": recent}
            if not self.workload:
                if self.discovery:
                    return {f"inspect_workload_{name}": self.described("initial_deployment", "deployment", name)
                            for name in sorted(self.discovery)}
                readiness = self.listing("discover_deployment_readiness", "deployments")
                if readiness.signature not in self.attempted:
                    return {"discover_workloads_with_missing_ready_replicas": readiness}
                if errors.signature not in self.attempted:
                    return {"locate_failure_destination": errors}
            elif errors.signature not in self.attempted:
                counts = deployment_counts(self.task.value("deployment", {}).get("replicas")) if self.task else None
                # A currently empty logging source cannot provide logs from the failing workload's new pods.
                empty_source = self.workload == errors.arguments["service_name"] and counts and counts[1] == 0
                if not empty_source:
                    return {"locate_failure_destination": errors}

        if isinstance(self.task, AdmissionInvestigation) and "endpoints" not in self.stage:
            endpoints = self.listing("endpoints", "endpoints")
            if endpoints.signature not in self.attempted:
                return {"verify_service_endpoints": endpoints}
        if isinstance(self.task, SelectorInvestigation) and not self.links.get(self.workload):
            return self.inspect_unlinked_pod()
        return super().available()

    def inspect_unlinked_pod(self):
        task = self.task
        replica = task.value("deployment", {}).get("replica")
        if not task.value("replica") and replica:
            check = self.described("replica", "replicaset", replica)
        elif task.value("replica") and not task.value("pod_candidates"):
            check = self.listing("pod_candidates", "pods")
        elif task.value("pod_candidates") and len(task.value("pod_candidates")) == 1 and not self.pod_signals:
            check = self.described("pod_detail", "pod", task.value("pod_candidates")[0])
        else:
            check = None
        if check and check.signature not in self.attempted:
            return {f"verify_{check.role}": check}
        # When the scoped Pod already explains a local startup failure, spend the rest on incident binding.
        if self.pod_signals and self.pod_signals["dns_pull_hosts"]:
            bundle = Check("bundle", "GetAppYAML", {"app_name": self.workload})
            if bundle.signature not in self.attempted:
                return {"bind_service_to_workload": bundle}
            topology = Check("upstream_topology", "GetServiceDependencies", {"service_name": self.workload})
            if TOOL_LIMIT - len(self.attempted) >= 2 and topology.signature not in self.attempted:
                return {"find_observed_upstream": topology}
            known = set().union(*self.services.values())
            callers = [Check("upstream_failure_log", "GetErrorLogs", {"namespace": self.ns, "service_name": name})
                       for name in self.upstreams if name in known]
            next_logs = {f"verify_failed_upstream_{c.arguments['service_name']}": c
                         for c in callers if c.signature not in self.attempted}
            if next_logs:
                return next_logs
            alerts = Check("availability_alerts", "GetAlerts", {})
            return {"find_availability_observation": alerts} if alerts.signature not in self.attempted else {}
        if "endpoints" not in self.stage:
            endpoints = self.listing("endpoints", "endpoints")
            if endpoints.signature not in self.attempted:
                return {"verify_service_endpoints": endpoints}
        return super().available()

    def admission_case(self):
        case = super().admission_case()
        evidence = case["observations"]
        e1 = evidence["E1"]
        if self.creation_events and evidence["E4"]["observed_material_competition"]:
            chronology = same_view_chronology(
                self.creation_events, self.ns, e1["bound_replicaset"], e1["referenced_service_account"],
                (e1["quota_rejection"] or {}).get("name"), self.stage["cross_view"],
            )
            if chronology:
                evidence["E4"]["same_view_chronology"] = chronology
        return case
