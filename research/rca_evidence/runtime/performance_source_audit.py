"""Offline, label-blind audit of native performance context sources.

Targets are discovered only from native GetAlerts. Source availability is
not an assertion of temporal alignment, metric attribution or causality.
No raw logs, manifests, identities or labels are exported.
"""
import argparse
from collections import Counter
import contextlib
import io
import json
from pathlib import Path

from benchmark_evidence_audit import case_paths
from asrs_performance import alert_rows
from performance_context_sources import log_context, dependency_context
from performance_code_scope import listed_paths, source_scope
from observation_helpers import response_status

ROOT = Path(__file__).resolve().parents[3]


def read(native, tool, **args):
    # The native adapter prints some query names. Keep the audit aggregate-only.
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return getattr(native, tool)(**args), None
    except (ValueError, TypeError, KeyError, OSError, AttributeError) as exc:
        return None, type(exc).__name__


def source_status(value, error=None):
    if error:
        return "native_exception"
    if isinstance(value, str) and value.strip().lower().startswith(
            ("no recent logs found", "no error logs found", "no active metric anomalies")):
        return "unverified_return"
    return response_status(value)


def audit_case(native, namespace):
    alerts, error = read(native, "GetAlerts")
    rows = alert_rows(alerts if isinstance(alerts, str) else str(alerts)) if not error else None
    result = {"alert_status": "parsed_aggregate" if rows is not None else
              "native_exception" if error else "unparsed_or_no_verified_alert",
              "categories": Counter(), "target_counts": Counter(), "sources": Counter(),
              "target_source_opportunities": Counter()}
    if rows is None:
        return result
    result["categories"].update({category for row in rows for category in row["categories"]})
    # Count unique service targets, not repeated alert rows or cases.
    cpu_targets = {row["target"] for row in rows if "cpu_signal" in row}
    co_targets = {row["target"] for row in rows if row.get("cpu_signal", {}).get("latency_increases")}
    result["target_source_opportunities"]["numeric_cpu_mechanism_indication"] += len(cpu_targets)
    result["target_source_opportunities"]["numeric_cpu_latency_coobservation"] += len(co_targets)
    result["target_source_opportunities"]["case_with_numeric_cpu_mechanism"] += bool(cpu_targets)
    result["target_source_opportunities"]["case_with_numeric_cpu_latency"] += bool(co_targets)
    for target in sorted({row["target"] for row in rows}):
        kind, name = target.split("/", 1)
        result["target_counts"][kind] += 1
        if kind == "app":
            calls = [
                ("app_yaml", "GetAppYAML", {"app_name": name}),
                ("error_logs", "GetErrorLogs", {"namespace": namespace, "service_name": name}),
                ("recent_logs", "GetRecentLogs", {"namespace": namespace, "service_name": name, "lines": 50}),
                ("dependencies", "GetServiceDependencies", {"service_name": name}),
            ]
        else:
            calls = [("node_detail", "DescribeResource",
                      {"resource_type": "nodes", "name": name, "namespace": None})]
        states, values = {}, {}
        for source, tool, args in calls:
            value, err = read(native, tool, **args)
            status = source_status(value, err)
            states[source] = status
            if status == "observed":
                values[source] = value
            result["sources"][source + ":" + status] += 1
        if kind == "app":
            if target in co_targets:
                counts = result["target_source_opportunities"]
                # Audit native tool opportunity only. Never read the
                # benchmark filesystem directly or report file names/text.
                listing, err=read(native,"ListCodeFiles",app_name=name)
                status=source_status(listing,err)
                code_rows=[(1,"ListCodeFiles",{"app_name":name},status,listing)]
                paths=listed_paths(listing,name) if status=="observed" else None
                for i,path in enumerate(paths or (),2):
                    raw,err=read(native,"GetSourceCode",app_name=name,file_path=path)
                    code_rows.append((i,"GetSourceCode",{"app_name":name,"file_path":path},
                                      source_status(raw,err),raw))
                scope=source_scope(code_rows,name)
                counts["cpu_latency_code_scope_"+scope["status"]]+=1
                counts["cpu_latency_listed_source_files"]+=scope["listed_count"] or 0
                counts["cpu_latency_observed_source_files"]+=scope["observed_count"]
                # Oracle-free target discovery, native tool opportunity
                # probe only (not the historical Agent trajectory).
                from types import SimpleNamespace
                from evidence_ledger import EvidenceLedger
                from asrs_performance import performance_conditions
                ledger=EvidenceLedger(namespace)
                def append(tool,args,raw,status):
                    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,
                        action_name=tool,action_input=args,observation=str(raw) if raw is not None else "",
                        error=None if status=="observed" else "unverified_audit_return"))
                append("GetAlerts",{},alerts,"observed")
                append("GetAppYAML",{"app_name":name},values.get("app_yaml"),states["app_yaml"])
                for _,tool,args,status,raw in code_rows:
                    append(tool,args,raw,status)
                candidate,detail=performance_conditions(ledger,
                    {"root_cause":"pod_cpu_overload","fault_object":target},observable=True)
                ready=detail["semantic_review_readiness"]
                counts["cpu_latency_semantic_input_"+ready["status"]]+=1
                if ready["status"]=="ready_for_semantic_review":
                    counts["cpu_latency_semantic_input_source_characters"]+=sum(
                        len(raw) for _,tool,_,status,raw in code_rows
                        if tool=="GetSourceCode" and status=="observed")
                    counts["cpu_latency_semantic_input_files"]+=ready["source_count"]
                assert not ready["native_acceptance_authorized"]
                summary = log_context(values.get("error_logs"), summary=True)
                recent = log_context(values.get("recent_logs"))
                topology = dependency_context(values.get("dependencies"), name)
                counts["cpu_latency_error_summary_" + summary["status"]] += 1
                counts["cpu_latency_recent_" + recent["status"]] += 1
                counts["cpu_latency_topology_" + topology] += 1
                for signal in set(summary["signals"]) | set(recent["signals"]):
                    counts["cpu_latency_log_signal_" + signal] += 1
            if states["app_yaml"] == "observed":
                result["target_source_opportunities"]["app_config"] += 1
            if any(states[s] == "observed" for s in ("error_logs", "recent_logs")):
                result["target_source_opportunities"]["app_any_log"] += 1
            if states["app_yaml"] == states["dependencies"] == "observed" and any(
                    states[s] == "observed" for s in ("error_logs", "recent_logs")):
                result["target_source_opportunities"]["app_config_dependency_log"] += 1
    return result


def probe(root, *, category=None):
    from adapters import engine
    groups = {}
    with engine(root):
        from tools.snapshot import KubernetesTools
        for path, case in case_paths(root, "boutique"):
            group = case.split("/")[1]
            if category is not None and group != category:
                continue
            native = KubernetesTools(str(path.parent), system="boutique", namespace="boutique")
            row = audit_case(native, "boutique")
            for key in ("all", group):
                summary = groups.setdefault(key, {"cases": 0, "alert_status": Counter(),
                    "categories": Counter(), "target_counts": Counter(), "sources": Counter(),
                    "target_source_opportunities": Counter()})
                summary["cases"] += 1
                summary["alert_status"][row["alert_status"]] += 1
                for field in ("categories", "target_counts", "sources", "target_source_opportunities"):
                    summary[field].update(row[field])
    if not groups:
        raise ValueError("No matching benchmark cases")
    return {"schema": 1, "scope": "native_alert_context_availability_not_causal_sufficiency",
            "groups": groups, "live_model_requests": 0,
            "limits": ["alert_windows_have_unspecified_timezone",
                       "configuration_and_logs_not_bound_to_metric_samples",
                       "no_per_pod_series_or_controlled_network_path_api",
                       "source_status_observed_does_not_validate_content",
                       "displayed_source_listing_not_complete_deployed_code_or_execution"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    parser.add_argument("--category")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = probe(args.data_root, category=args.category)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(report, f, indent=2, sort_keys=True)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
