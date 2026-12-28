"""Label-blind inventory of Cloud-OpsBench snapshot evidence sources.

Only tool_cache.json, raw_data/logs.json, and existence of listed code files
are inspected; no labels or code contents are read. Presence of a
source family is a necessary input opportunity, never a certified condition,
proof of completeness, or a score. The optional creation probe uses actual
native snapshot reads with oracle access to recorded query keys; it is NOT
an Agent trajectory or an accuracy/efficiency experiment.
"""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from types import SimpleNamespace

from rca_layout import activate

activate()

from observation_helpers import response_status

ROOT = Path(__file__).resolve().parents[3]
RULES = Path(__file__).resolve().parents[1] / "configs/evidence_rules.json"
RESOURCE_KINDS = {
    "pods": "pod", "services": "service", "deployments": "deployment",
    "statefulsets": "statefulset", "replicasets": "replicaset",
    "nodes": "node", "resourcequota": "quota", "resourcequotas": "quota",
    "serviceaccounts": "account", "secrets": "secret",
    "persistentvolumeclaims": "pvc", "persistentvolumes": "pv",
    "storageclasses": "storage_class", "endpoints": "endpoint",
    "events": "event", "configmaps": "configmap", "ingresses": "ingress",
}
DIRECT_FAMILIES = {
    "GetAppYAML": "app_yaml", "GetClusterConfiguration": "cluster_config",
    "GetAlerts": "alerts", "GetErrorLogs": "error_logs",
    "GetRecentLogs": "recent_logs", "GetServiceDependencies": "dependencies",
    "CheckServiceConnectivity": "connectivity",
    "CheckNodeServiceStatus": "component_status",
    "ListCodeFiles": "code_listing", "GetSourceCode": "source_code",
}
# Conservative source-family map: alternatives are OR, members of one
# alternative are AND. These are retrieval opportunities, not semantic gates.
REQUIREMENT_SOURCES = {
    "account_inventory": (("account_inventory",),),
    "backend_binding": (("service_detail", "deployment_detail", "pod_detail"),),
    "client_config": (("app_yaml",), ("configmap_detail",)),
    "client_failure": (("error_logs",), ("recent_logs",), ("connectivity",)),
    "code": (("source_code",),),
    "creation_event": (("failed_create",),),
    "db_config": (("app_yaml",), ("configmap_detail",)),
    "db_error": (("error_logs",), ("recent_logs",)),
    "dependency": (("dependencies",),),
    "endpoint_state": (("endpoint_inventory",), ("service_detail",)),
    "event_link": (("failed_create",), ("scheduling_event",), ("event_inventory",)),
    "gateway_config": (("app_yaml",), ("ingress_detail",)),
    "image_event": (("image_event",),),
    "logs": (("error_logs",), ("recent_logs",)),
    "node_component": (("component_status",),),
    "node_inventory": (("node_inventory",), ("cluster_config",)),
    "node_placement": (("pod_detail",), ("pod_inventory",)),
    "node_resources": (("node_detail",),),
    "pod_inventory": (("pod_inventory",),),
    "pod_spec": (("app_yaml",), ("pod_detail",)),
    "pod_state": (("pod_detail",), ("pod_inventory",)),
    "probe_config": (("app_yaml",), ("pod_detail",)),
    "probe_event": (("probe_event",),),
    "pv_inventory": (("pv_inventory",),),
    "pvc_state": (("pvc_detail",), ("pvc_inventory",)),
    "quota": (("quota_inventory", "quota_detail"), ("quota_rejection",)),
    "request": (("quota_rejection",), ("app_yaml",)),
    "scheduler_event": (("scheduling_event",),),
    "secret_inventory": (("secret_inventory",),),
    "service_config": (("service_detail",), ("app_yaml",)),
    "service_inventory": (("service_inventory",),),
    "storage_class": (("storage_class_inventory",), ("storage_class_detail",)),
    "storage_event": (("storage_event",),),
    "workload_config": (("app_yaml",), ("deployment_detail",)),
    "workload_status": (("deployment_detail",), ("deployment_inventory",)),
}


def parsed_queries(cache):
    for key, raw in cache.items():
        tool, sep, encoded = key.partition(":")
        if not sep:
            if tool in DIRECT_FAMILIES:
                yield tool, {}, raw
            continue
        try:
            args = json.loads(encoded)
        except (TypeError, ValueError):
            continue
        if isinstance(args, dict) and (tool in DIRECT_FAMILIES or tool in {"GetResources", "DescribeResource"}):
            yield tool, args, raw


def inventory_query(args):
    return not any(args.get(k) for k in ("name", "label_selector", "output_yaml", "output"))


def source_families(cache, *, raw_logs_available=False, listed_code_available=False):
    families, statuses = set(), Counter()
    for tool, args, raw in parsed_queries(cache):
        kind = RESOURCE_KINDS.get(args.get("resource_type"))
        source = DIRECT_FAMILIES.get(tool)
        if tool == "GetResources" and kind and inventory_query(args):
            source = kind + "_inventory"
        elif tool == "DescribeResource" and kind and args.get("name"):
            source = kind + "_detail"
        if not source:
            continue
        status = response_status(raw)
        if status == "observed" and tool == "GetResources":
            lines = [line for line in raw.splitlines() if line.strip()] if isinstance(raw, str) else []
            header = lines[0].split() if lines else []
            if len(lines) < 2 or not (header[:1] == ["NAME"] or
                    (kind == "event" and "REASON" in header and "MESSAGE" in header)):
                status = "unknown"
        statuses[source + ":" + status] += 1
        if status != "observed":
            continue
        families.add(source)
        if tool == "DescribeResource" and isinstance(raw, str):
            if kind == "replicaset" and re.search(r"(?m)^\s*Warning\s+FailedCreate\b", raw):
                families.add("failed_create")
                if re.search(r"(?m)^\s*Warning\s+FailedCreate\b.*exceeded quota:", raw, re.I):
                    families.add("quota_rejection")
            if kind == "pod":
                for label, pattern in (
                    ("scheduling_event", r"(?m)^\s*Warning\s+FailedScheduling\b"),
                    ("probe_event", r"(?m)^\s*Warning\s+Unhealthy\b"),
                    ("image_event", r"(?m)^\s*Warning\s+(?:Failed|BackOff)\b.*(?:image|pull)"),
                    ("storage_event", r"(?m)^\s*Warning\s+(?:FailedMount|FailedAttachVolume)\b"),
                ):
                    if re.search(pattern, raw, re.I):
                        families.add(label)
    if raw_logs_available:
        families.add("recent_logs")
    if listed_code_available:
        families.add("source_code")
    return families, statuses


def listed_code_exists(case_path, cache):
    """Check only paths exposed by ListCodeFiles, never traverse code blindly."""
    root = (case_path / "code").resolve()
    for tool, args, raw in parsed_queries(cache):
        app = args.get("app_name")
        if tool != "ListCodeFiles" or not isinstance(app, str) or not isinstance(raw, dict):
            continue
        service = (root / app).resolve()
        if service == root or not service.is_relative_to(root):
            continue
        for item in raw.get("files", []):
            if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                continue
            path = (service / item["path"]).resolve()
            if path.is_relative_to(service) and path.is_file() and path.stat().st_size:
                return True
    return False


def requirement_available(key, families):
    return any(set(alternative) <= families for alternative in REQUIREMENT_SOURCES.get(key, ()))


def bundle_available(bundle, families):
    required = bundle["requires"]
    return bool(required) and all(requirement_available(key, families) for key in required)


def case_paths(root, system=None):
    for cache in sorted((root / "benchmark").glob("*/*/*/tool_cache.json")):
        parts = cache.relative_to(root / "benchmark").parts
        if len(parts) == 4 and (system is None or parts[0] == system):
            yield cache, "/".join(parts[:3])


def audit(root, rule_path, *, system=None):
    raw_rules = rule_path.read_bytes()
    rules = json.loads(raw_rules)["rules"]
    required = sorted({req for rule in rules for stage in ("support", "refute", "attribution")
                       for bundle in rule[stage] for req in bundle["requires"]})
    groups = defaultdict(lambda: {"cases": 0, "families": Counter(), "requirements": Counter(),
                                  "rule_stage_opportunities": Counter(), "cache_statuses": Counter()})
    cases, errors = [], []
    for cache, case in case_paths(root, system):
        try:
            data = cache.read_bytes()
            recorded = json.loads(data)
            if not isinstance(recorded, dict):
                raise ValueError("cache_not_mapping")
            logs = cache.parent / "raw_data/logs.json"
            raw_logs_available = False
            if logs.is_file():
                try:
                    log_data = json.loads(logs.read_bytes())
                    raw_logs_available = isinstance(log_data, dict) and any(bool(v) for v in log_data.values())
                except (ValueError, OSError):
                    pass
            families, statuses = source_families(recorded, raw_logs_available=raw_logs_available,
                                                  listed_code_available=listed_code_exists(cache.parent, recorded))
        except (OSError, ValueError, TypeError) as exc:
            errors.append({"case": case, "error": type(exc).__name__})
            continue
        possible = [key for key in required if requirement_available(key, families)]
        opportunities = [rule["id"] + ":" + stage for rule in rules
                         for stage in ("support", "refute", "attribution")
                         if any(bundle_available(bundle, families) for bundle in rule[stage])]
        cases.append({"case": case, "cache_sha256": sha256(data).hexdigest(),
                      "families": sorted(families), "candidate_requirements": possible})
        for group in ("all", case.split("/")[0], "/".join(case.split("/")[:2])):
            row = groups[group]
            row["cases"] += 1
            row["families"].update(families)
            row["requirements"].update(possible)
            row["rule_stage_opportunities"].update(opportunities)
            row["cache_statuses"].update(statuses)
    if not cases:
        raise ValueError("No readable benchmark tool caches")
    return {"schema": 1, "scope": "label_blind_source_opportunity_not_semantic_coverage",
            "rule_sha256": sha256(raw_rules).hexdigest(), "rules": len(rules),
            "requirement_types": required,
            "unmapped_requirements": [key for key in required if key not in REQUIREMENT_SOURCES],
            "groups": dict(groups), "cases": cases, "read_errors": errors,
            "live_model_requests": 0}


def probe_creation(root):
    """Exhaustive relevant native reads in admission caches; not an Agent run."""
    from adapters import engine
    from asrs_snapshot import CREATION_CAUSES, ACCOUNT_CAUSE, evaluate_snapshot, creation_view
    from evidence_ledger import EvidenceLedger
    from asrs_decision import decide
    rows = []
    with engine(root) as runtime:
        from tools.snapshot import KubernetesTools
        rules = runtime.component.load_rules()
        for cache, case in case_paths(root, "boutique"):
            if case.split("/")[1] != "admission":
                continue
            data = json.loads(cache.read_bytes())
            native = KubernetesTools(str(cache.parent), system="boutique", namespace="boutique")
            ledger = EvidenceLedger("boutique")
            for tool, args, _ in parsed_queries(data):
                kind = RESOURCE_KINDS.get(args.get("resource_type"))
                if args.get("namespace") != "boutique":
                    continue
                if tool == "DescribeResource" and kind in {"deployment", "replicaset", "account", "quota"}:
                    if not args.get("name"):
                        continue
                elif tool == "GetResources" and kind in {"account", "quota"} and inventory_query(args):
                    if any(args.get(k) for k in ("show_labels", "output_wide")):
                        continue
                else:
                    continue
                try:
                    raw = getattr(native, tool)(**args)
                    error = None
                except (TypeError, ValueError) as exc:
                    raw, error = "", type(exc).__name__
                if not isinstance(raw, str):
                    raw = json.dumps(raw, ensure_ascii=False)
                ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1, action_name=tool,
                              action_input=args, observation=raw, error=error))
            # Candidate objects come from observed Deployment names, not labels.
            names = sorted({e["args"]["name"] for e in ledger.entries if e["status"] == "observed"
                            and e["tool"] == "DescribeResource"
                            and RESOURCE_KINDS.get(e["args"].get("resource_type")) == "deployment"})
            failed = [name for name in names if creation_view(ledger, workload=name)["binding"].positive]
            proposals = [{"root_cause": cause, "fault_object": "namespace/boutique"}
                         for cause in sorted(CREATION_CAUSES - {ACCOUNT_CAUSE})] if failed else []
            proposals += [{"root_cause": ACCOUNT_CAUSE, "fault_object": "app/" + name} for name in failed]
            conditions, assessed = [], []
            evaluated = []
            for proposal in proposals:
                candidate, details = evaluate_snapshot(ledger, proposal, runtime.component, rules)
                assessed.append(candidate)
                evaluated.append((candidate, details))
                verdicts = {k: v.value for k, v in candidate.conditions.items()}
                conditions.append({"identity": candidate.identity, "conditions": verdicts,
                                   "link_limit": details.get("link_limit"),
                                   "historical_mechanisms": details.get("historical_mechanisms", []),
                                   "locally_linked_mechanisms": details.get("locally_linked_mechanisms", []),
                                   "quota_capture_context": details.get("quota_capture_context", {})})
            local = [candidate.identity for candidate in assessed
                     if decide(assessed, scope="snapshot", proposed=candidate.identity, format_valid=True,
                               remaining_tools=0, remaining_models=0,
                               acceptance_policy="bml_ablation")["decision"] == "accept"]
            from asrs_bounded import graded_decide
            graded = [graded_decide(evaluated, proposed=c.identity, format_valid=True,
                                    remaining_tools=0, remaining_models=0)
                      for c in assessed if all(c.conditions[k] == "supported" for k in "BML")]
            rows.append({"case": case, "native_reads": len(ledger.entries), "bound_failed_workloads": len(failed),
                         "candidates": conditions, "local_ablation_opportunities": local,
                         "graded_local_opportunities": graded})
    candidates = [c for row in rows for c in row["candidates"]]
    bml = [c for c in candidates if all(c["conditions"][k] == "supported" for k in "BML")]
    return {"scope": "oracle_native_read_opportunity_not_agent_performance",
            "cases": len(rows), "cases_with_bound_workload": sum(bool(r["bound_failed_workloads"]) for r in rows),
            "candidate_count": len(candidates), "bml_supported": len(bml),
            "bml_supported_by_x": dict(Counter(c["conditions"]["X"] for c in bml)),
            "fully_qualified": sum(all(v == "supported" for v in c["conditions"].values()) for c in candidates),
            "cases_with_unique_local_ablation_opportunity": sum(bool(r["local_ablation_opportunities"]) for r in rows),
            "quota_capture_context_states": dict(Counter(c["quota_capture_context"]["state"] for c in candidates if c["quota_capture_context"])),
            "cases_with_cross_checked_quota_inventory": sum(any(c["quota_capture_context"].get("state") == "cross_checked_displayed_inventory" for c in row["candidates"]) for row in rows),
            "graded_candidate_terminal_statuses": dict(Counter(g["terminal_status"] for row in rows
                                                       for g in row["graded_local_opportunities"])),
            "graded_bounded_accepted_cases": sum(any(g["terminal_status"] == "resolved_bounded_local" for g in
                                                    row["graded_local_opportunities"]) for row in rows),
            "graded_provisional_cases": sum(any(g["terminal_status"] == "provisionally_resolved" for g in
                                                row["graded_local_opportunities"]) for row in rows),
            "case_rows": rows, "live_model_requests": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    parser.add_argument("--rules", type=Path, default=RULES)
    parser.add_argument("--system")
    parser.add_argument("--probe-creation", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = audit(args.data_root, args.rules, system=args.system)
    if args.probe_creation:
        if args.system not in (None, "boutique"):
            parser.error("Creation probe supports boutique only")
        # Native and historical modules have a workspace lifetime. Import the
        # native implementation only while engine has configured its paths.
        report["creation_probe"] = probe_creation(args.data_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps({"cases": len(report["cases"]), "rules": report["rules"],
                      "groups": {k: v["cases"] for k, v in report["groups"].items()},
                      "read_errors": len(report["read_errors"]),
                      "unmapped_requirements": report["unmapped_requirements"],
                      "creation_probe": {k: v for k, v in report.get("creation_probe", {}).items() if k != "case_rows"},
                      "live_model_requests": 0}, ensure_ascii=False))


if __name__ == "__main__":
    main()
