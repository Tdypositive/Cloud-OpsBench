"""Audit incident-attribution evidence through the public snapshot tools.

The evaluator chooses the four cohorts and joins answers after each replay.
The investigation callback receives the public prompt, namespace and tool
facade only. A supported snapshot chain uses explicit scoped proxy rules.
"""

import argparse
import json
import re
import sys
from collections import Counter
from decimal import Decimal
from pathlib import Path

import yaml

from audit_cold_start import describe, field, investigate, replica_binding, rows, run_case
from audit_paths import DEFAULT_OUTPUT, DEFAULT_SOURCE, read_json


FAMILIES = (
    "service_selector_mismatch",
    "missing_service_account",
    "namespace_cpu_quota_exceeded",
    "mysql_invalid_port",
)
TCP_REFUSAL = re.compile(r"dial tcp\s+((?:\d+\.){3}\d+):(\d+):[^\n]*?connection refused", re.I)
CPU_QUOTA = re.compile(
    r"exceeded quota: ([\w.-]+), requested: requests\.cpu=(\d+(?:\.\d+)?m?), "
    r"used: requests\.cpu=(\d+(?:\.\d+)?m?), limited: requests\.cpu=(\d+(?:\.\d+)?m?)\b",
    re.I,
)
MISSING_ACCOUNT = re.compile(r'serviceaccount "([^"]+)" not found', re.I)
REPLICAS = re.compile(r"(\d+) desired \| \d+ updated \| (\d+) total \| (\d+) available")


def cpu(quantity):
    return Decimal(quantity[:-1]) / 1000 if quantity.endswith("m") else Decimal(quantity)


def frontend_entries(raw):
    if isinstance(raw, list):
        for value in raw:
            yield from frontend_entries(value)
    elif isinstance(raw, dict):
        if "http.req.id" in raw and "timestamp" in raw:
            yield raw
        for pattern in raw.get("patterns", []):
            if isinstance(pattern, dict) and "sample" in pattern:
                yield from frontend_entries(pattern["sample"])
    elif isinstance(raw, str):
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            return
        if decoded != raw:
            yield from frontend_entries(decoded)


def request_links(call, namespace):
    services, service_ref = call("GetResources", resource_type="services", namespace=namespace, name="")
    service_rows = rows(services, ["NAME", "TYPE", "CLUSTER-IP"])
    endpoints = {}
    for name, parts in service_rows.items():
        if len(parts) < 6:
            continue
        for port in re.findall(r"(?:^|,)(\d+)(?::\d+)?/TCP", parts[4]):
            endpoints.setdefault((parts[2], port), set()).add(name)
    result = {}
    for tool in ("GetRecentLogs", "GetErrorLogs"):
        raw, log_ref = call(tool, service_name="frontend", namespace=namespace)
        for entry in frontend_entries(raw):
            if not entry["http.req.id"] or not entry["timestamp"] or not isinstance(entry.get("error"), str):
                continue
            found = TCP_REFUSAL.search(entry["error"])
            if found and len(names := endpoints.get(found.groups(), ())) == 1:
                name = next(iter(names))
                result.setdefault(name, {"destination": ":".join(found.groups()),
                                         "timestamp": entry["timestamp"], "log_ref": log_ref,
                                         "service_ref": service_ref})
    return result


def application_bundle(call, namespace, app):
    raw, ref = call("GetAppYAML", app_name=app)
    try:
        kinds = {
            obj.get("kind") for obj in yaml.safe_load_all(raw)
            if isinstance(obj, dict)
            and obj.get("metadata", {}).get("name") == app
            and obj.get("metadata", {}).get("namespace") == namespace
            and obj.get("metadata", {}).get("labels", {}).get("app") == app
        }
    except yaml.YAMLError:
        return None
    return ref if {"Service", "Deployment"} <= kinds else None


def selector_checks(ledger, call, namespace, links):
    checks = []
    for item in ledger["verifications"]:
        if item["template"] != "service_selector_mismatch" or item["status"] != "supports":
            continue
        app = item["object"].removeprefix("app/")
        deployment, dep_ref = describe(call, "deployment", app, namespace)
        spec = REPLICAS.search(field(deployment, "Replicas"))
        pods = item["evidence"]["live_pods"]
        complete = bool(spec and len(pods) == int(spec[1]) == int(spec[2]) == int(spec[3]) > 0
                        and field(deployment, "OldReplicaSets") == "<none>")
        checks.append({
            "mechanism": item["template"], "target": item["object"], "local_support": True,
            "request_link": links.get(app), "app_bundle_ref": application_bundle(call, namespace, app),
            "snapshot_condition": complete, "condition_ref": dep_ref,
            "local_evidence": item["evidence"], "competing_reasons": [],
        })
    return checks


def admission_checks(ledger, call, namespace, links):
    checks = []
    for target, discovery in ledger["object_leads"].items():
        if not target.startswith("app/") or "replicas_unready" not in discovery:
            continue
        app = target.removeprefix("app/")
        deployment, dep_ref, replica, events, rs_ref = replica_binding(call, namespace, app)
        if not replica:
            continue
        spec = REPLICAS.search(field(deployment, "Replicas"))
        account = field(deployment, "Service Account")
        rejected = [line.strip() for line in events.splitlines()
                    if re.match(r"^\s*Warning\s+FailedCreate\s+", line)]
        reasons, qs, event_ages = set(), {}, {}
        for line in rejected:
            displayed_age = line.split()[2]
            sa = MISSING_ACCOUNT.search(line)
            if sa and sa[1] == account and f"{namespace}/{account}:" in line:
                reasons.add("service_account")
                event_ages.setdefault("service_account", set()).add(displayed_age)
                continue
            if match := CPU_QUOTA.search(line):
                name, requested, used, hard = match.groups()
                if cpu(requested) + cpu(used) > cpu(hard):
                    quota, ref = describe(call, "resourcequota", name, namespace)
                    if re.search(r"(?m)^\s*requests\.cpu\s+\S+\s+\S+\s*$", quota):
                        qs[name] = {"quota_ref": ref, "request": requested, "usage": used, "limit": hard}
                        reasons.add("cpu_quota")
                        event_ages.setdefault("cpu_quota", set()).add(displayed_age)
                        continue
            reasons.add("other_rejection")
            event_ages.setdefault("other_rejection", set()).add(displayed_age)

        variants = []
        if "service_account" in reasons:
            variants.append(("missing_service_account", target, "service_account", {"account": account}))
        if qs:
            variants.append(("namespace_cpu_quota_exceeded", "namespace/" + namespace, "cpu_quota", {"quotas": qs}))
        if not variants:
            continue
        raw, end_ref = call("GetResources", resource_type="endpoints", namespace=namespace, name="")
        endpoints = rows(raw, ["NAME", "ENDPOINTS", "AGE"])
        empty = endpoints.get(app, [])[1:2] == ["<none>"]
        bundle_ref = application_bundle(call, namespace, app)
        for mechanism, target, cause, facts in variants:
            conflicts = reasons - {cause}
            if cause == "service_account":
                raw, account_ref = call("GetResources", resource_type="serviceaccounts", namespace=namespace, name="")
                if account in rows(raw, ["NAME"]):
                    conflicts.add("account_present_in_snapshot")
                    facts["account_present_ref"] = account_ref
            checks.append({
                "mechanism": mechanism, "target": target, "affected_workload": app,
                "local_support": True, "request_link": links.get(app), "app_bundle_ref": bundle_ref,
                "snapshot_condition": bool(spec and int(spec[1]) > 0 and int(spec[2]) == int(spec[3]) == 0 and empty
                                           and field(deployment, "OldReplicaSets") == "<none>"),
                "condition_ref": dep_ref, "endpoint_ref": end_ref,
                "local_evidence": {
                    "rejecting_replicaset_ref": rs_ref, "replicaset": replica,
                    "snapshot_displayed_event_ages": {k: sorted(v) for k, v in event_ages.items()},
                    **facts,
                },
                "competing_reasons": sorted(conflicts),
            })
    return checks


def mysql_checks(ledger, call, namespace):
    checks = []
    for item in ledger["verifications"]:
        if item["template"] != "mysql_invalid_port" or item["status"] != "supports":
            continue
        app = item["object"].removeprefix("app/")
        config = item["evidence"]["declared_host_port"]
        raw, ref = call("GetErrorLogs", service_name=app, namespace=namespace)
        target = rf"\b{re.escape(config['host'])}(?:\.{re.escape(namespace)})?:{config['port']}\b"
        # Deliberately require target and refusal in one log line. The declared
        # configuration and generic connection errors are different facts.
        observed = any(
            re.search(target, line, re.I) and re.search(r"connection refused", line, re.I)
            for line in raw.splitlines()
        )
        checks.append({
            "mechanism": item["template"], "target": item["object"], "local_support": True,
            "request_link": {"log_ref": ref} if observed else None,
            "app_bundle_ref": config["ref"], "snapshot_condition": False,
            "local_evidence": item["evidence"], "competing_reasons": [],
            "scope_limit": "runtime_client_configuration_adoption",
        })
    return checks


def investigate_attribution(query, namespace, call):
    ledger = investigate(query, namespace, call)
    if namespace == "boutique":
        links = request_links(call, namespace)
        checks = selector_checks(ledger, call, namespace, links) + admission_checks(ledger, call, namespace, links)
    else:
        checks = mysql_checks(ledger, call, namespace)
    for item in checks:
        missing = [key for key in ("request_link", "app_bundle_ref", "snapshot_condition") if not item[key]]
        item["gaps"] = missing + item["competing_reasons"]
        item["classification"] = ("competing_evidence" if item["competing_reasons"] else
                                  "incomplete" if missing else "scoped_snapshot_chain")
    return {"checks": checks}


def summaries(results):
    rows = []
    for family in FAMILIES:
        cohort = [r for r in results if r["benchmark_mechanism"] == family]
        matches = [r["matched_check"] for r in cohort if r["matched_check"] is not None]
        count = Counter(item["classification"] for item in matches)
        rows.append((family, len(cohort), len(matches), sum(bool(c["request_link"]) for c in matches),
                     count["scoped_snapshot_chain"], count["competing_evidence"]))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    source, out = args.source.resolve(), args.output.resolve()
    if out.is_relative_to(source):
        parser.error("Output must be outside Cloud-OpsBench.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source / "agents" / "cloudops_skill_agent"))
    from tools.cloudops import create_k8s_tools

    results = []
    for path in sorted((source / "benchmark").glob("*/*/*/metadata.json")):
        meta = read_json(path)
        answer = meta["result"]
        if answer["root_cause"] not in FAMILIES:
            continue
        row = run_case(path.parent, meta["namespace"], meta["query"], create_k8s_tools,
                       investigator=investigate_attribution)
        options = [item for item in row["checks"] if item["mechanism"] == answer["root_cause"]
                   and item["target"] == answer["fault_object"]]
        # Multiple affected workloads can point to one namespace. All checks are retained.
        matched = min(options, key=lambda x: (x["classification"] != "scoped_snapshot_chain",
                    len(x["gaps"]), x.get("affected_workload", ""))) if options else None
        results.append({"case": path.parent.relative_to(source / "benchmark").as_posix(),
                        "benchmark_mechanism": answer["root_cause"], "matched_check": matched, **row})
    out.mkdir(parents=True, exist_ok=True)
    target = out / "attribution_availability.jsonl"
    temp = target.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8") as f:
        for row in results:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    temp.replace(target)
    for row in summaries(results):
        print(*row)


if __name__ == "__main__":
    main()
