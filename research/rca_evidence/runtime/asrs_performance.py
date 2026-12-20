"""Structured performance alert context, without causal promotion.

Native alerts are service/node aggregates. No per-Pod resource series,
path-controlled measurement or request-level timing is certified by them.
Traffic rate drops and retransmission spikes are not packet loss rates.
"""
import json
import re
from datetime import datetime
from decimal import Decimal

from asrs_decision import Candidate, Finding
from asrs_scheduling import observed_rows, same_read
from observation_helpers import decode_log

APP_CAUSES = frozenset({"pod_cpu_overload", "pod_network_delay"})
NODE_CAUSES = frozenset({"node_network_delay", "node_network_packet_loss"})
CAUSES = APP_CAUSES | NODE_CAUSES
KINDS = {
    "RESOURCE_SATURATION [cpu_cfs]": "cpu_throttling_summary",
    "RESOURCE_SATURATION [cpu core]": "service_cpu_rate",
    "RESOURCE_SATURATION [cpu]": "service_cpu_rate",
    "RESOURCE_SATURATION [cpu utilization]": "node_cpu_utilization",
    "LATENCY_DEGRADATION [Slow Response]": "service_latency",
    "TRAFFIC_ANOMALY [Network Drop]": "traffic_rate_drop",
    "NETWORK_QUALITY_DEGRADED [TCP Retransmission]": "tcp_retransmission",
    "THROUGHPUT_DROP [RPS]": "request_rate_drop",
    "ERROR_SPIKE [Success Rate Drop]": "success_rate_drop",
}


# Parse the native displayed values, not the rounded percentage change.
# An alert row is one shared capture window, not an independent time series.
_NUMBER = r"(?:\d{1,12})(?:\.\d{1,12})?"


def numeric_cpu_signal(row, name):
    """Positive aggregate mechanism indication; never a Pod-level M proof."""
    evidence = row["evidence"]
    throttle = [line for line in evidence if line.startswith("RESOURCE_SATURATION [cpu_cfs] |")]
    usage = [line for line in evidence if line.partition(" | ")[0] in
             {"RESOURCE_SATURATION [cpu core]", "RESOURCE_SATURATION [cpu]"}]
    latency = [line for line in evidence if line.startswith("LATENCY_DEGRADATION [Slow Response] |")]
    if len(throttle) != 1 or len(usage) != 1:
        return None
    t = re.fullmatch(r"RESOURCE_SATURATION \[cpu_cfs\] \| (?:Val: (" + _NUMBER
        + r")s \(Throttled\)|Val=(" + _NUMBER + r")s throttled)", throttle[0])
    u = re.fullmatch(r"RESOURCE_SATURATION \[cpu(?: core)?\] \| Normal=(" + _NUMBER
        + r") cores -> Current=(" + _NUMBER + r") cores \(\+[0-9.]+%\)", usage[0])
    if not t or not u:
        return None
    seconds = t[1] or t[2]
    if Decimal(seconds) <= 0 or Decimal(u[2]) <= Decimal(u[1]):
        return None
    effects = []
    if len(latency) == 1:
        # Older native alert records omit the target prefix and append
        # Peak fields. The validated enclosing service row binds the
        # unprefixed metric. Explicit foreign prefixes remain invalid.
        parts = latency[0].split(" | ")[1:]
        previous_metric = False
        for part in parts:
            peak = re.fullmatch(r"Peak=(" + _NUMBER + r")ms", part)
            if peak and previous_metric and effects and Decimal(peak[1]) >= Decimal(effects[-1]["current_ms"]):
                previous_metric = False
                continue
            m = re.fullmatch(r"(?:" + re.escape(name) + r"-)?(p(?:50|90|95|99))latency: Normal=("
                + _NUMBER + r")ms -> Current=(" + _NUMBER + r")ms \(\+[0-9.]+%\)", part)
            if not m or Decimal(m[3]) <= Decimal(m[2]) or Decimal(m[2]) <= 0:
                effects = []
                break
            effects.append({"quantile":m[1], "normal_ms":m[2], "current_ms":m[3]})
            previous_metric = True
        if len({v["quantile"] for v in effects}) != len(effects):
            effects = []
    return {"throttled_seconds_displayed": seconds, "normal_cores":u[1],
            "current_cores":u[2], "latency_increases":effects,
            "scope":"service_aggregate_same_alert_row",
            "limits":["throttle_measurement_denominator_unverified",
                      "service_cpu_not_single_container_cpu",
                      "co_observation_not_causal_attribution"]}


def alert_rows(raw):
    """Reject malformed/partial structure; do not interpret absence as normal."""
    # GetAlerts returns a native dict; the tool executor converts it to
    # str(dict), which is not JSON. Accept only safely decoded mappings,
    # then apply the same structural validation as before.
    if not isinstance(raw, str):
        return None
    data = decode_log(raw)
    if not isinstance(data, dict) or data.get("status") != "has_anomalies":
        return None
    rows = data.get("alerts")
    if not isinstance(rows, list) or type(data.get("alert_count")) is not int or data["alert_count"] != len(rows):
        return None
    result = []
    for row in rows:
        if not isinstance(row, dict):
            return None
        kind, name, window = row.get("type"), row.get("name"), row.get("time_range")
        if (kind not in {"Service", "Node"} or not isinstance(name, str)
                or not re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?", name)
                or not isinstance(window, str) or row.get("status") != "ABNORMAL"):
            return None
        try:
            start, end = [datetime.strptime(t, "%Y-%m-%d %H:%M:%S") for t in window.split(" ~ ")]
            if end <= start:
                return None
        except ValueError:
            return None
        evidence = row.get("evidence")
        if not isinstance(evidence, list) or not evidence or not all(isinstance(line, str) for line in evidence):
            return None
        # Preserve categories, not arbitrary metric text. Window timezone
        # is unspecified, so never align it to other source timestamps.
        categories = sorted({KINDS.get(line.partition(" | ")[0], "unclassified") for line in evidence})
        entry = {"target": ("app/" if kind == "Service" else "node/") + name,
                 "window": window, "timezone": "unspecified", "categories": categories}
        if kind == "Service":
            signal = numeric_cpu_signal(row, name)
            if signal is not None:
                entry["cpu_signal"] = signal
        result.append(entry)
    return result


def scoped_positive_rows(raw):
    """Recover validated service rows from an intact mixed envelope.

    This is positive local context only, not cluster-wide coverage. Reuse
    the existing scoped validator; do not merge rows or capture windows.
    """
    from code_semantic_review import scoped_service_alerts
    data=decode_log(raw)
    if not isinstance(data,dict) or not isinstance(data.get("alerts"),list):
        return []
    names={row["name"] for row in data["alerts"] if isinstance(row,dict)
           and row.get("type")=="Service" and isinstance(row.get("name"),str)
           and re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?",row["name"])}
    result=[]
    for name in sorted(names):
        local=scoped_service_alerts(raw,name)
        if local is None:
            continue
        result.extend(dict(parsed,scoped_alert_limits={
            "unvalidated_unrelated_rows":local["unvalidated_unrelated_rows"],
            "unattributed_request_error_rows":local["unattributed_request_error_rows"],
            "scope":"positive_service_rows_not_cluster_coverage"})
            for _,parsed in local["rows"])
    return result


def performance_context(ledger, *, observable=False):
    readings = [(entry["step"], raw) for entry, raw in observed_rows(ledger)
                if entry["tool"] == "GetAlerts" and not entry["args"]]
    attempts = [e for e in ledger.entries if e["tool"]=="GetAlerts" and not e["args"]]
    ref, raw = same_read(readings)
    if raw is None:
        reason = ("conflicting_observations" if len(readings)>1 else
                  "attempted_no_observed_return" if attempts else "not_requested")
        return {"rows": [], "source_conflicts": sorted(r for r, _ in readings) if len(readings) > 1 else [],
                "source_ref": None, "status": "unverified","source_reason":reason}
    parsed = alert_rows(raw)
    if parsed is None and observable:
        local=scoped_positive_rows(raw)
        if local:
            return {"rows":local,"source_conflicts":[],"source_ref":ref,
                    "status":"observed_scoped_aggregate","source_reason":"parsed_scoped_aggregate"}
    return {"rows": parsed or [], "source_conflicts": [], "source_ref": ref,
            "status": "observed_aggregate" if parsed is not None else "unverified",
            "source_reason": "parsed_aggregate" if parsed is not None else "unsupported_or_malformed_return"}


def performance_proposals(ledger, *, observable=False):
    context = performance_context(ledger, observable=observable)
    targets = {row["target"] for row in context["rows"]}
    if observable:
        from network_scope import scope_questions, placement_context, node_origins
        questions = scope_questions(context)
        if questions:
            placement = placement_context(ledger)
            for question in questions:
                targets.update(node_origins(question, placement))
    return [{"root_cause": cause, "fault_object": target}
            for target in sorted(targets) for cause in sorted(APP_CAUSES if target.startswith("app/") else NODE_CAUSES)]


def performance_conditions(ledger, proposal, *, observable=False):
    cause, target = proposal["root_cause"], proposal["fault_object"]
    context = performance_context(ledger,observable=observable)
    rows = [row for row in context["rows"] if row["target"] == target]
    b = m = l = x = Finding()
    # An app-scoped alert alone does not prove workload identity.
    # In observable mode an independent exact manifest can bind the app
    # object, but never attributes the aggregate metric to a particular Pod.
    if context["source_conflicts"]:
        b = Finding(source_conflicts=frozenset(context["source_conflicts"]))
    info = {"validator": "snapshot_performance_context", "link_scope": "aggregate_alert_only",
            "coverage": "unverified", "next_checks": [],
            "performance_context": {"rows": rows, "source_ref": context["source_ref"],
                                    "status": context["status"], "source_reason":context["source_reason"]},
            "coverage_limits": ["per_pod_cpu_series_unavailable",
                                "controlled_network_path_measurements_unverified",
                                "request_window_and_path_binding_unverified"]}
    if observable and cause in APP_CAUSES and target.startswith("app/") and not context["source_conflicts"]:
        # Independent object identity does not depend on a selected mechanism.
        from observation_helpers import resource_type
        from evidence_ledger import deployment_manifest
        from asrs_scheduling import check, quantity
        app = target[4:]
        namespace = getattr(ledger,"namespace",None)
        def yaml_read(e):
            return e["tool"]=="GetAppYAML" and e["args"].get("app_name")==app
        def describe_read(e):
            args=e["args"]
            return (e["tool"]=="DescribeResource" and resource_type(args)=="deployments"
                    and args.get("namespace")==namespace and args.get("name")==app)
        attempts = [e for e in ledger.entries if yaml_read(e)]
        describe_attempts = [e for e in ledger.entries if describe_read(e)]
        observed = observed_rows(ledger)
        yaml_rows=[(e["step"], raw) for e,raw in observed if yaml_read(e)]
        desc_rows=[(e["step"], raw) for e,raw in observed if describe_read(e)]
        ref, raw = same_read(yaml_rows)
        spec = deployment_manifest(raw,namespace,app) if raw and namespace else None
        desc_ref, desc = same_read(desc_rows)
        conflicts={r for source in (yaml_rows,desc_rows) if len({v for _,v in source})>1
                   for r,_ in source}
        def exact_top_field(text,key):
            matches=re.findall(r"(?m)^"+re.escape(key)+r":[ \t]*([^\r\n]*)$",text)
            return matches[0].strip() if len(matches)==1 else None
        paths={}
        if spec is not None and type(ref) is int and ref!=0:
            paths["deployment_manifest"]=ref
        if (namespace and isinstance(desc,str) and type(desc_ref) is int and desc_ref!=0
                and exact_top_field(desc,"Name")==app and exact_top_field(desc,"Namespace")==namespace
                and exact_top_field(desc,"Selector")
                and re.fullmatch(r"\d+ desired \| \d+ updated \| \d+ total \| \d+ available \| \d+ unavailable",
                                 exact_top_field(desc,"Replicas") or "")):
            paths["deployment_description"]=desc_ref
        from asrs_code_defect import app_pod_context
        pods,pod_conflicts=app_pod_context(ledger,app)
        conflicts.update(pod_conflicts)
        if conflicts:
            b=Finding(source_conflicts=frozenset(conflicts))
        elif paths or pods:
            refs=set(paths.values())|{r for r,_ in pods}
            if rows and type(context["source_ref"]) is int:
                refs.add(context["source_ref"])
            b=Finding(frozenset(refs))
            info["performance_object_binding"]={"refs":sorted(b.positive),
                "paths":sorted(set(paths)|({"scoped_pod_app_label"} if pods else set())),
                "scope":"application_identity_not_individual_pod_metric_attribution"}
        else:
            from asrs_code_defect import scoped_alert_binding_anchor
            anchor=(context["source_ref"] if rows and type(context["source_ref"]) is int
                    else scoped_alert_binding_anchor(ledger,app))
            offers=[]
            if anchor is not None and not attempts:
                offers.append(check("GetAppYAML",{"app_name":app},anchor,
                    "An exact same-namespace Deployment manifest binds the application object.",
                    "The returned manifest cannot establish the application identity."))
            if anchor is not None and namespace and not describe_attempts:
                offers.append(check("DescribeResource",{"namespace":namespace,
                    "resource_type":"deployments","name":app},anchor,
                    "An exact scoped Deployment description binds the application object.",
                    "The returned description cannot establish the application identity."))
            if offers:
                info["next_checks"]=offers
                info["next_check_obligations"]=["B"]
                info["shared_binding"]={"predicate":"application_identity",
                    "scope":"snapshot","namespace":namespace,"target":target}
                info["advisor_read_alternatives"]=[[offer] for offer in offers]
        info["native_condition_limits"]={"M":"no_validated_native_path","L":"no_validated_native_path"}
    if observable and cause == "pod_cpu_overload" and target.startswith("app/"):
        signals = [dict(row["cpu_signal"], window=row["window"]) for row in rows
                   if "cpu_signal" in row]
        if len(rows) == len(signals) == 1 and type(context["source_ref"]) is int:
            signal = signals[0]
            if rows[0].get("scoped_alert_limits"):
                signal["scoped_alert_limits"]=rows[0]["scoped_alert_limits"]
            info["mechanism_indication"] = dict(signal, refs=[context["source_ref"]],
                status="aggregate_mechanism_observed_not_candidate_verified")
            # Preserve positive context only from the exact scoped reads.
            # These are not time-aligned to the alert; never use absence
            # as evidence against code or downstream failure.
            from performance_context_sources import log_context, dependency_context
            source_context = []
            for e, raw in observed_rows(ledger):
                args = e["args"]
                if args.get("service_name") != target[4:]:
                    continue
                if (e["tool"] in {"GetErrorLogs","GetRecentLogs"}
                        and args.get("namespace") == getattr(ledger,"namespace",None)):
                    item = log_context(raw, summary=e["tool"]=="GetErrorLogs")
                    if item["status"] != "unverified":
                        source_context.append(dict(item,ref=e["step"],source=e["tool"]))
                elif e["tool"]=="GetServiceDependencies":
                    topology = dependency_context(raw,target[4:])
                    if topology != "unverified":
                        source_context.append({"status":topology,"ref":e["step"],"source":e["tool"]})
            info["performance_competing_context"] = source_context
            from performance_code_scope import ledger_source_scope
            info["performance_code_scope"] = ledger_source_scope(ledger,target[4:])
            # Distinguish no validated native causal test from merely not
            # having read an existing tool. Code inspection is possible but
            # is not yet a validated path to M/L for this candidate.
            info["native_condition_limits"]={"M":"no_validated_native_path",
                                              "L":"no_validated_native_path"}
            # Configuration remains optional context, not a new read goal
            # after B is established. Never assign M/L/X credit to these reads.
            if attempts:
                template = (spec or {}).get("template")
                template = template.get("spec") if isinstance(template, dict) else None
                containers = template.get("containers") if isinstance(template, dict) else None
                limits = []
                if isinstance(containers, list) and containers:
                    for container in containers:
                        resources = container.get("resources") if isinstance(container, dict) else None
                        resource_limits = resources.get("limits") if isinstance(resources, dict) else None
                        value = resource_limits.get("cpu") if isinstance(resource_limits, dict) else None
                        parsed = quantity(str(value), "cpu") if type(value) in (str, int, float) else None
                        if parsed is None or parsed <= 0:
                            limits = []
                            break
                        limits.append(str(parsed))
                info["cpu_configuration_context"] = {"refs": [ref] if limits else [],
                    "positive_limits": limits, "scope":"deployment_template_not_metric_attribution"}
    candidate=Candidate(f"{cause}@{target}", "snapshot", b, m, l, x)
    if observable and cause=="pod_cpu_overload" and target.startswith("app/"):
        from performance_semantic_review import prepare_packet, readiness_summary
        info["semantic_review_readiness"]=readiness_summary(prepare_packet(ledger,candidate,info))
        if (candidate.conditions["B"] == "supported"
                and not any(v in {"conflict", "refuted"} for v in candidate.conditions.values())
                and info.get("mechanism_indication", {}).get("latency_increases")):
            from performance_code_scope import semantic_source_checks
            anchor = info["mechanism_indication"]["refs"][0]
            info["semantic_source_checks"] = semantic_source_checks(ledger, target[4:], anchor)
    return candidate, info
