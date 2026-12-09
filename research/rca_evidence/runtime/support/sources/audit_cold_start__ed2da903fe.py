"""Read-only development replay of public-input discovery, ledger and predicates."""

import argparse
import contextlib
import hashlib
import io
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

import yaml

from audit_paths import DEFAULT_OUTPUT, DEFAULT_SOURCE, read_json
from evidence_semantics import response_status

REQUIRED_FACTS = {
    "service_selector_mismatch": {"empty_endpoint_row", "service_selector", "replicaset_owner", "live_pods"},
    "missing_service_account": {"deployment_account", "replicaset_owner", "matched_failed_create_event"},
    "mysql_invalid_port": {"abnormal_pod_owner", "declared_host_port", "service_ports"},
}


def field(text, key):
    prefix = key + ":"
    return next(
        (line.strip()[len(prefix):].strip() for line in text.splitlines()
         if line.strip().startswith(prefix)),
        "",
    )


def rows(text, prefix):
    lines = text.splitlines()
    if not lines or not lines[0].split()[:len(prefix)] == prefix:
        return {}
    return {parts[0]: parts for line in lines[1:] if (parts := line.split())}


def label_map(text):
    matches = text.split(",")
    if not text or any("=" not in value for value in matches):
        return None
    return dict(part.split("=", 1) for part in matches)


def describe(call, kind, name, namespace):
    result, ref = call("DescribeResource", resource_type=kind, name=name, namespace=namespace)
    if field(result, "Name") == name and field(result, "Namespace") == namespace:
        return result, ref
    return "", ref


def replica_binding(call, namespace, deployment):
    text, ref = describe(call, "deployment", deployment, namespace)
    pieces = field(text, "NewReplicaSet").split()
    if not pieces or pieces[0] == "<none>":
        return text, ref, "", "", 0
    replica = pieces[0]
    detail, detail_ref = describe(call, "replicaset", replica, namespace)
    if field(detail, "Controlled By") != "Deployment/" + deployment:
        return text, ref, "", "", 0
    return text, ref, replica, detail, detail_ref


def verify_selector(call, namespace, app, pods, endpoint_ref, binding):
    _, dep_ref, replica, _, replica_ref = binding
    service, service_ref = describe(call, "service", app, namespace)
    selector = label_map(field(service, "Selector"))
    facts = {"empty_endpoint_row": {"value": "<none>", "ref": endpoint_ref}}
    if selector:
        facts["service_selector"] = {"value": selector, "ref": service_ref}
    if replica:
        facts["replicaset_owner"] = {"replicaset": replica, "deployment": app, "ref": replica_ref}
    result = {"template": "service_selector_mismatch", "object": "app/" + app,
              "scope": "same-name Service and Deployment, observed Pods owned by its current ReplicaSet",
              "status": "unknown", "evidence": facts}
    if not selector or not replica:
        return result

    comparable, mismatches = [], []
    for pod in pods:
        if not pod.startswith(replica + "-"):
            continue
        raw, pod_ref = describe(call, "pod", pod, namespace)
        if field(raw, "Controlled By") != "ReplicaSet/" + replica:
            continue
        text, labels_ref = call(
            "GetResources", resource_type="pods", namespace=namespace, name=pod, show_labels=True
        )
        records = rows(text, ["NAME", "READY", "STATUS"])
        items = records.get(pod)
        if not items or "LABELS" not in text.splitlines()[0].split():
            continue
        labels = label_map(items[-1])
        if labels is None:
            continue
        comparable.append({"pod_owner_ref": pod_ref, "labels_ref": labels_ref,
                           "name": pod, "labels": labels})
        mismatches.append(any(labels.get(key) != val for key, val in selector.items()))

    if comparable:
        facts.update({"workload_replica": dep_ref, "live_pods": comparable})
        result["status"] = "supports" if all(mismatches) else "refutes"
    return result


def verify_service_account(namespace, app, binding):
    deployment, deployment_ref, replica, detail, detail_ref = binding
    account = field(deployment, "Service Account")
    status = "unknown"
    facts = {}
    if replica and account:
        facts = {
            "deployment_account": {"value": account, "ref": deployment_ref},
            "replicaset_owner": {"replicaset": replica, "deployment": app, "ref": detail_ref},
        }
        replicas = re.search(r"(\d+) desired.*?\|\s+(\d+) total", field(deployment, "Replicas"))
        if replicas:
            desired, total = map(int, replicas.groups())
            facts["snapshot_deployment_replicas"] = {
                "desired": desired, "total": total, "ref": deployment_ref,
            }
        for line in detail.splitlines():
            if "FailedCreate" not in line:
                continue
            absent = re.search(r'serviceaccount\s+"([^"]+)"\s+not found', line, re.I)
            lookup = re.search(r"service account ([a-z0-9.-]+)/([a-z0-9.-]+)", line, re.I)
            if absent and lookup and absent[1] == account and lookup.groups() == (namespace, account):
                facts["matched_failed_create_event"] = {
                    "reason": "FailedCreate", "missing_account": account,
                    "namespace": namespace, "ref": detail_ref,
                }
                status = "supports"
                break
    return {"template": "missing_service_account", "object": "app/" + app,
            "scope": "workload Pod creation", "status": status, "evidence": facts}


def mysql_declared_target(text, namespace, app):
    try:
        docs = [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]
    except yaml.YAMLError:
        return None
    docs = {
        (d.get("kind"), d.get("metadata", {}).get("name")): d for d in docs
        if d.get("metadata", {}).get("namespace") == namespace
    }
    deployment = docs.get(("Deployment", app), {})
    containers = deployment.get("spec", {}).get("template", {}).get("spec", {}).get("containers", [])
    declared = set()
    for container in containers:
        values = {}
        for item in container.get("envFrom", []):
            for ref_name, kind in (("secretRef", "Secret"), ("configMapRef", "ConfigMap")):
                ref = item.get(ref_name, {}).get("name")
                config = docs.get((kind, ref), {})
                fields = config.get("stringData", {}) if kind == "Secret" else config.get("data", {})
                values.update({k: str(v) for k, v in fields.items() if k.endswith(("MYSQL_HOST", "MYSQL_PORT"))})
        for item in container.get("env", []):
            key = item.get("name", "")
            if key.endswith(("MYSQL_HOST", "MYSQL_PORT")):
                values.pop(key, None)
                if "value" in item:
                    values[key] = str(item["value"])
        declared.update(
            (v, values[k[:-4] + "PORT"]) for k, v in values.items()
            if k.endswith("MYSQL_HOST") and k[:-4] + "PORT" in values
        )
    if len(declared) == 1:
        host, port = next(iter(declared))
        if re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", host) and port.isdecimal():
            return host, int(port)
    return None


def verify_mysql(call, namespace, app, pod_binding):
    raw, config_ref = call("GetAppYAML", app_name=app)
    declared = mysql_declared_target(raw, namespace, app)
    facts = {"abnormal_pod_owner": pod_binding}
    result = {"template": "mysql_invalid_port", "object": "app/" + app,
              "scope": "declared client target versus same-namespace Service, not failing request attribution",
              "status": "unknown", "evidence": facts}
    if declared:
        host, port = declared
        facts["declared_host_port"] = {"host": host, "port": port, "ref": config_ref}
        target, target_ref = describe(call, "service", host, namespace)
        exposed = {int(n) for n in re.findall(r"(?m)^Port:\s+(?:\S+\s+)?(\d+)/TCP\b", target)}
        if exposed:
            facts["service_ports"] = {"value": sorted(exposed), "ref": target_ref}
            result.update({"status": "supports" if port not in exposed else "refutes",
                           "declared_port": port, "service_ports": sorted(exposed)})
    return result


def investigate(query, namespace, call):
    """Only receives the public description, namespace and a tool callback."""
    sources = defaultdict(dict)
    pods, pod_ref = call("GetResources", resource_type="pods", namespace=namespace, name="")
    deploys, dep_ref = call("GetResources", resource_type="deployments", namespace=namespace, name="")
    endpoints, endpoint_ref = call("GetResources", resource_type="endpoints", namespace=namespace, name="")
    alerts, alert_ref = call("GetAlerts")
    pod_rows = rows(pods, ["NAME", "READY", "STATUS"])
    dep_rows = rows(deploys, ["NAME", "READY", "UP-TO-DATE", "AVAILABLE"])
    end_rows = rows(endpoints, ["NAME", "ENDPOINTS", "AGE"])
    if isinstance(alerts, dict):
        for item in alerts.get("alerts", []):
            kind = item.get("type", "").lower()
            name = item.get("name")
            if name and kind in {"service", "node"}:
                sources[("node/" if kind == "node" else "app/") + name]["alert"] = alert_ref
            if entry := item.get("entry_service"):
                sources["app/" + entry]["entry_alert"] = alert_ref
    for name, parts in end_rows.items():
        # Only a literal <none> inside a returned endpoint row is used.
        if parts[1:2] == ["<none>"]:
            sources["app/" + name]["empty_endpoints"] = endpoint_ref
    for name, parts in dep_rows.items():
        count = re.fullmatch(r"(\d+)/(\d+)", parts[1]) if len(parts) >= 5 else None
        if count and count[1] != count[2]:
            sources["app/" + name]["replicas_unready"] = dep_ref

    crash = {}
    for pod, parts in pod_rows.items():
        if len(parts) < 4 or parts[2] in {"Completed", "Succeeded"}:
            continue
        fraction = parts[1].split("/")
        if parts[2] == "Running" and len(fraction) == 2 and fraction[0] == fraction[1]:
            continue
        description, ref = describe(call, "pod", pod, namespace)
        owner = field(description, "Controlled By")
        if not owner.startswith("ReplicaSet/"):
            if owner.startswith("StatefulSet/"):
                sources["app/" + owner.split("/", 1)[1]]["unready_pod_owner"] = [pod_ref, ref]
            continue
        rs, rs_ref = describe(call, "replicaset", owner.split("/", 1)[1], namespace)
        workload = field(rs, "Controlled By")
        if not workload.startswith("Deployment/"):
            continue
        app = workload.split("/", 1)[1]
        refs = [pod_ref, ref, rs_ref]
        sources["app/" + app]["unready_pod_owner"] = refs
        if parts[2] == "CrashLoopBackOff":
            crash[app] = refs

    outcomes = []
    for target, evidence in sorted(sources.items()):
        if not target.startswith("app/"):
            continue
        app = target.split("/", 1)[1]
        if app not in dep_rows:
            continue
        if "empty_endpoints" in evidence or "replicas_unready" in evidence:
            binding = replica_binding(call, namespace, app)
            if "empty_endpoints" in evidence:
                outcomes.append(verify_selector(call, namespace, app, pod_rows, endpoint_ref, binding))
            if "replicas_unready" in evidence:
                outcomes.append(verify_service_account(namespace, app, binding))
        if app in crash and namespace == "train-ticket":
            outcomes.append(verify_mysql(call, namespace, app, crash[app]))
    for outcome in outcomes:
        outcome["missing"] = sorted(REQUIRED_FACTS[outcome["template"]] - outcome["evidence"].keys())
    return {"public_query": query, "namespace": namespace, "object_leads": dict(sources),
            "verifications": outcomes}


def run_case(path, namespace, query, create_tools, *, investigator=investigate):
    registry = {tool.name: tool for tool in create_tools(str(path), namespace)}
    trace, prior = [], {}

    def call(tool_name, **parameters):
        tool = registry[tool_name]
        normalized = tool.args_schema.model_validate(parameters).model_dump() if tool.args_schema else parameters
        key = tool_name, json.dumps(normalized, sort_keys=True)
        if key not in prior:
            with contextlib.redirect_stdout(io.StringIO()):
                raw = tool._run(**normalized)
            ref = len(trace) + 1
            encoded = json.dumps(raw, ensure_ascii=False, sort_keys=True).encode("utf-8")
            status = response_status(raw)
            trace.append({"ref": ref, "tool": tool_name, "arguments": normalized,
                          "response_status": status,
                          "response_sha256": hashlib.sha256(encoded).hexdigest()})
            prior[key] = (raw if status == "observed" else ""), ref
        return prior[key]

    ledger = investigator(query, namespace, call)
    return ledger | {"calls": trace}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--only", help="Run a single system/category/id")
    args = parser.parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    if output.is_relative_to(source):
        parser.error("Output must be outside the benchmark.")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(source / "agents" / "cloudops_skill_agent"))
    from tools.cloudops import create_k8s_tools

    paths = sorted((source / "benchmark").glob("*/*/*/metadata.json"))
    if args.only:
        paths = [path for path in paths if path.parent.relative_to(source / "benchmark").as_posix() == args.only]
        if len(paths) != 1:
            parser.error("Unknown single case.")

    records = []
    for index, p in enumerate(paths, 1):
        metadata = read_json(p)
        ledger = run_case(p.parent, metadata["namespace"], metadata["query"], create_k8s_tools)
        # The private side only scores after the policy has finished.
        result = metadata["result"]
        actual = result["fault_object"]
        key = p.parent.relative_to(source / "benchmark").as_posix()
        records.append({"case": key, "answer_evaluation_only": result,
                        "target_in_leads": actual in ledger["object_leads"], **ledger})
        if index % 100 == 0:
            print(f"{index} cases", flush=True)
    if args.only:
        print(json.dumps(records[0], ensure_ascii=False, indent=2))
        return
    assert len(records) == 754
    dest = output / "cold_start_audit.jsonl"
    with dest.with_suffix(".tmp").open("w", encoding="utf-8") as f:
        for row in records:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    dest.with_suffix(".tmp").replace(dest)
    print("Target in candidates by object kind:", Counter(
        r["answer_evaluation_only"]["fault_object"].split("/", 1)[0]
        for r in records if r["target_in_leads"]))
    for template in ("service_selector_mismatch", "missing_service_account", "mysql_invalid_port"):
        expected = [r for r in records if r["answer_evaluation_only"]["root_cause"] == template]
        predictions = [r for r in records if any(
            v["template"] == template and v["status"] == "supports" for v in r["verifications"])]
        confirmed = [
            r for r in expected if any(
                v["template"] == template and v["status"] == "supports"
                and v["object"] == r["answer_evaluation_only"]["fault_object"] for v in r["verifications"]
            )
        ]
        print(template, "expected", len(expected), "supported correct local claim", len(confirmed),
              "supported some candidate", len(predictions))


if __name__ == "__main__":
    main()
