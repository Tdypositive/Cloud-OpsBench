"""Bind snapshot observations for the three frozen stopping comparisons."""

import re

from audit_attribution import TCP_REFUSAL, application_bundle, frontend_entries
from run_pilot import Snapshot, decode_log, require, rows, sha
from run_selection import load


def candidate(identifier, obj, mechanism, description, local=False, link=False, conflict=False,
              local_refs=(), association_refs=()):
    return {"id": identifier, "object": obj, "mechanism": mechanism, "description": description,
            "local": local, "association": link, "competition": conflict,
            "local_refs": list(local_refs), "association_refs": list(association_refs)}


def association(snapshot, workload):
    namespace = snapshot.namespace
    services = snapshot.listing("services")
    service_ref = snapshot.calls[-1]["ref"]
    table = rows(services, ["NAME", "TYPE", "CLUSTER-IP"])
    destinations = {}
    for name, fields in table.items():
        if len(fields) < 5:
            continue
        for port in re.findall(r"(?:^|,)(\d+)(?::\d+)?/TCP", fields[4]):
            destinations.setdefault((fields[2], port), set()).add(name)
    for tool in ("GetRecentLogs", "GetErrorLogs"):
        raw = snapshot.call(tool, namespace=namespace, service_name="frontend")
        evidence = None
        for entry in frontend_entries(decode_log(raw)):
            text = entry.get("error")
            if not isinstance(text, str) or not (entry["http.req.id"] and entry["timestamp"]):
                continue
            target = TCP_REFUSAL.search(text)
            if target is None or destinations.get(target.groups()) != {workload}:
                continue
            evidence = {"source_service": "frontend", "request_id": entry["http.req.id"],
                        "timestamp": entry["timestamp"], "destination": ":".join(target.groups()),
                        "failure": "connection refused", "resolved_service": workload,
                        "tools": [service_ref, snapshot.calls[-1]["ref"]]}
            break
        if evidence is not None:
            return evidence
    return None


def bundle(snapshot, workload):
    def call(tool, **params):
        return snapshot.call(tool, **params), snapshot.calls[-1]["ref"]

    return application_bundle(call, snapshot.namespace, workload)


def selector(source, recorded):
    snapshot = Snapshot(source, "boutique/service/50")
    case = recorded["selection_frozen"]["cases"][0]
    positive = recorded["selection_summary"]["comparisons"][0]["arms"]["cdea"]
    local = positive["steps"][-1]["verified_evidence"]
    facts = case["facts"]
    dep = case["prefix_facts"]["deployment"]["value"]
    require(case["id"] == snapshot.case and positive["verdict"] == "supports" and local["owner_verified"],
            "No verified selector observation in frozen replay")
    workload = facts["workload"]
    local_ref = {
        "selector": facts["service_selector"], "namespace": snapshot.namespace, "pod": local["pod"],
        "actual_labels": local["labels"], "owner_from_detail": facts["replicaset"],
        "replicaset_actual_replicas": facts["replicaset_replicas"],
    }
    binding_ref = bundle(snapshot, workload)
    impact = association(snapshot, workload)
    ready = re.search(r"1 desired \| 1 updated \| 1 total \| 1 available", dep["replicas"]) is not None
    is_linked = bool(binding_ref and impact and ready and facts["endpoints"] == "<none>"
                     and dep["old_replicas"] == "<none>")
    require(is_linked, "Selector case could not establish the preregistered scoped association")
    observed = {"E1": local_ref, "E2": {"endpoints": facts["endpoints"], "replica_counts": dep["replicas"],
                                       "old_replicasets": dep["old_replicas"], "app_bundle_ref": binding_ref},
                "E3": impact}
    return {**snapshot.record(), "observations": observed,
            "candidates": [
                candidate("port", f"app/{workload}", "service_port_mapping", "Service port mapping mismatch"),
                candidate("selector", f"app/{workload}", "service_selector_mismatch", "Service selector excludes the backend",
                          local=True, link=is_linked, local_refs=("E1",), association_refs=("E2", "E3")),
                candidate("network", f"app/{workload}", "service_network_reachability", "Other service network reachability failure"),
            ]}


def admission(source, recorded):
    snapshot = Snapshot(source, "boutique/admission/13")
    trace = recorded["admission_trace"]
    require(trace["metadata"]["namespace"] == snapshot.namespace, "Admission trace namespace drift")
    verified = trace["facts"]
    deployment = verified["deployment"]["value"]
    workload = deployment["name"]
    rejections = verified["rejections"]["value"]
    current_quota = verified["quota_now"]["value"]
    cross_view = verified["cross_view"]["value"]
    review = trace["controller_events"][-1]["review"]
    historical = recorded["first_pilot"]["P2"]["admission"]
    require(trace["decision"] == "abstain" and review["quota_constraint_now"]
            and rejections["account"] and cross_view["same_message"]
            and cross_view["common_time_basis"] == "unverified",
            "Expected a current quota constraint and unresolved competition")
    endpoint_rows = rows(snapshot.listing("endpoints"), ["NAME", "ENDPOINTS", "AGE"])
    endpoint = endpoint_rows.get(workload)
    snapshot.calls[-1]["excerpt"] = endpoint
    binding_ref = bundle(snapshot, workload)
    impact = association(snapshot, workload)
    is_linked = bool(binding_ref and impact and endpoint and endpoint[1] == "<none>"
                     and rejections["replicas"] == "0 current / 1 desired"
                     and deployment["old_replicas"] == "<none>")
    require(is_linked, "Admission case could not establish the preregistered scoped association")
    observed = {
        "E1": {"namespace": snapshot.namespace, "workload": workload,
               "replicaset": rejections["replica"], "account_missing_rejection": rejections["account"],
               "quota_rejection": rejections["quota"]["message"], "current_quota": current_quota,
               "current_cpu_request": rejections["request"]},
        "E2": {"endpoints": endpoint[1], "replica_counts": deployment["replicas"],
               "app_bundle_ref": binding_ref, "linked_failure": impact},
        "E3": {"same_quota_message_replicaset_age": cross_view["replicaset_age"],
               "same_quota_message_namespace_ages": cross_view["namespace_ages"],
               "attested_common_capture_time": False,
               "account_observed_in_separate_current_listing": historical["calls"][-1]["excerpt"][0],
               "account_rejection_ages": historical["rs_account_ages"]},
    }
    return {**snapshot.record(), "observations": observed,
            "candidates": [
                candidate("quota", f"namespace/{snapshot.namespace}", "namespace_cpu_quota_exceeded",
                          "CPU request quota blocks creation", local=True, link=is_linked, conflict=True,
                          local_refs=("E1",), association_refs=("E2",)),
                candidate("network", f"app/{workload}", "service_network_reachability",
                          "Other network reachability failure"),
                candidate("account", f"app/{workload}", "missing_service_account", "Missing configured service account",
                          local=True, link=is_linked, conflict=True, local_refs=("E1",), association_refs=("E2",)),
            ]}


def mysql(source, recorded):
    item = recorded["first_pilot"]["P2"]["mysql"]
    case = Snapshot(source, "trainticket/runtime/58")
    require(item["case"] == case.case and item["local_gate"] == "eligible"
            and item["runtime_adoption"] == "unknown"
            and not item["explicit_declared_endpoint_in_refusal_line"], "Unusable MySQL comparison prefix")
    client = item["client"]
    host = item["host"]
    return {**case.record(), "observations": {
        "E1": {"client": client, "namespace": case.namespace, "declared_host": host,
               "declared_port": item["declared_port"], "target_service_tcp_ports": item["tcp_ports"]},
        "E2": {"refusal_lines_by_view": item["refusal_lines_by_view"], "runtime_adoption": "unknown",
               "explicit_declared_endpoint_in_refusal_line": False},
    }, "candidates": [
        candidate("database", f"app/{host}", "database_not_listening", "Database process not listening"),
        candidate("routing", f"app/{host}", "database_service_routing", "Database Service routing failure"),
        candidate("client_port", f"app/{client}", "mysql_invalid_port", "Declared MySQL client port differs from Service",
                  local=True, local_refs=("E1",)),
    ]}


def freeze(source, parent):
    select = parent / "真实LLM预实验" / "results"
    integration = parent / "集成预实验" / "results"
    paths = {
        "selection_frozen": select / "frozen.json",
        "selection_summary": select / "summary.json",
        "admission_trace": integration / "B_admission.json",
        "integration_summary": integration / "summary.json",
        "first_pilot": parent / "results.json",
    }
    recorded = {key: load(path) for key, path in paths.items()}
    refs = {str(path): sha(path.read_bytes()) for path in paths.values()}
    require(refs[str(paths["admission_trace"])] ==
            recorded["integration_summary"]["trajectories"]["B_admission"]["trace_sha256"],
            "Admission trace differs from verified integration summary")
    cases = [generate(source, recorded) for generate in (selector, admission, mysql)]
    return cases, refs
