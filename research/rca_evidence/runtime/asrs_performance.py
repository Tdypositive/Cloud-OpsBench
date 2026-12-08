"""Structured performance alert context, without causal promotion.

Native alerts are service/node aggregates. No per-Pod resource series,
path-controlled measurement or request-level timing is certified by them.
Traffic rate drops and retransmission spikes are not packet loss rates.
"""
import json
import re
from datetime import datetime

from asrs_decision import Candidate, Finding
from asrs_scheduling import observed_rows, same_read
from observation_helpers import decode_log

APP_CAUSES = frozenset({"pod_cpu_overload", "pod_network_delay"})
NODE_CAUSES = frozenset({"node_network_delay", "node_network_packet_loss"})
CAUSES = APP_CAUSES | NODE_CAUSES
KINDS = {
    "RESOURCE_SATURATION [cpu_cfs]": "cpu_throttling_summary",
    "RESOURCE_SATURATION [cpu core]": "service_cpu_rate",
    "RESOURCE_SATURATION [cpu utilization]": "node_cpu_utilization",
    "LATENCY_DEGRADATION [Slow Response]": "service_latency",
    "TRAFFIC_ANOMALY [Network Drop]": "traffic_rate_drop",
    "NETWORK_QUALITY_DEGRADED [TCP Retransmission]": "tcp_retransmission",
    "THROUGHPUT_DROP [RPS]": "request_rate_drop",
    "ERROR_SPIKE [Success Rate Drop]": "success_rate_drop",
}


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
        result.append({"target": ("app/" if kind == "Service" else "node/") + name,
                       "window": window, "timezone": "unspecified", "categories": categories})
    return result


def performance_context(ledger):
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
    return {"rows": parsed or [], "source_conflicts": [], "source_ref": ref,
            "status": "observed_aggregate" if parsed is not None else "unverified",
            "source_reason": "parsed_aggregate" if parsed is not None else "unsupported_or_malformed_return"}


def performance_proposals(ledger):
    rows = performance_context(ledger)["rows"]
    targets = {row["target"] for row in rows}
    return [{"root_cause": cause, "fault_object": target}
            for target in sorted(targets) for cause in sorted(APP_CAUSES if target.startswith("app/") else NODE_CAUSES)]


def performance_conditions(ledger, proposal):
    cause, target = proposal["root_cause"], proposal["fault_object"]
    context = performance_context(ledger)
    rows = [row for row in context["rows"] if row["target"] == target]
    b = m = l = x = Finding()
    # Even an app-scoped alert is not proof of a named Pod identity.
    # Record the bound alert object separately; no causal promotion.
    if context["source_conflicts"]:
        b = Finding(source_conflicts=frozenset(context["source_conflicts"]))
    info = {"validator": "snapshot_performance_context", "link_scope": "aggregate_alert_only",
            "coverage": "unverified", "next_checks": [],
            "performance_context": {"rows": rows, "source_ref": context["source_ref"],
                                    "status": context["status"], "source_reason":context["source_reason"]},
            "coverage_limits": ["per_pod_cpu_series_unavailable",
                                "controlled_network_path_measurements_unverified",
                                "request_window_and_path_binding_unverified"]}
    return Candidate(f"{cause}@{target}", "snapshot", b, m, l, x), info
