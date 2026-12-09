"""Bind observed configuration and TCP failure to the same real request."""

from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OBS = HERE / "observations"
APPS = ("frontend", "checkout", "catalog")
FAILED_CONNECTION = {"TimeoutError", "ConnectionRefusedError"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def need(condition, error):
    if not condition:
        raise ValueError(error)


def single(items):
    return items[0] if len(items) == 1 else None


def owned_by(obj, kind, uid):
    return any(x["kind"] == kind and x["uid"] == uid and x.get("controller") is True
               for x in obj["metadata"].get("ownerReferences", ()))


def reference(state, role):
    identity = lambda collection: single([x for x in state[collection] if x["metadata"]["name"] == role])
    deployment, service = identity("deployments"), identity("services")
    if not deployment or not service or deployment["metadata"]["namespace"] != service["metadata"]["namespace"]:
        return None
    suid, duid = service["metadata"]["uid"], deployment["metadata"]["uid"]
    selector = service["spec"].get("selector") or {}
    alternatives = []
    for pod in state["pods"]:
        pm = pod["metadata"]
        if (pm["namespace"] != service["metadata"]["namespace"] or not selector or pm.get("deletionTimestamp")
                or not all(pm.get("labels", {}).get(key) == value for key, value in selector.items())
                or not any(c["type"] == "Ready" and c["status"] == "True" for c in pod["status"].get("conditions", ()))):
            continue
        rs = single([x for x in state["replicasets"] if owned_by(pod, "ReplicaSet", x["metadata"]["uid"])
                     and owned_by(x, "Deployment", duid)])
        ends = [x for sl in state["endpointslices"] if any(
            o["kind"] == "Service" and o["uid"] == suid for o in sl["metadata"].get("ownerReferences", ()))
                for x in (sl.get("endpoints") or ()) if x.get("targetRef", {}).get("uid") == pm["uid"]
                and x.get("conditions", {}).get("ready") is True]
        if not rs or not single(ends) or ends[0]["addresses"] != [pod["status"].get("podIP")]:
            continue
        container = single([c for c in pod["spec"]["containers"] if c["name"] == "app"])
        if not container:
            continue
        pairs = [(e["name"], e["value"]) for e in container.get("env", ()) if "value" in e]
        if len({k for k, _ in pairs}) != len(pairs):
            continue
        alternatives.append({
            "namespace": pm["namespace"], "pod": pm["name"], "pod_uid": pm["uid"], "replicaset_uid": rs["metadata"]["uid"],
            "deployment_uid": duid, "deployment_generation": deployment["metadata"]["generation"],
            "service_uid": suid, "ip": service["spec"]["clusterIP"], "ports": sorted(
                x["port"] for x in service["spec"]["ports"] if x.get("protocol", "TCP") == "TCP"),
            "env": dict(pairs), "image": container["image"]})
    return single(alternatives)


def time(text):
    return datetime.fromisoformat(text)


def qualify(run):
    before = {app: reference(run["before"], app) for app in APPS}
    after = {app: reference(run["after"], app) for app in APPS}
    return qualify_observed_chain(run, before, after)


def qualify_observed_chain(run, before, after):
    unknown = {"snapshot": "unresolved", "incident": "unresolved"}
    if any(not v for v in before.values()) or before != after:
        return unknown
    runtime, target = before["checkout"], before["catalog"]
    host, _, port_text = runtime["env"].get("TARGET_ADDRESS", "").partition(":")
    if not port_text.isdecimal() or host != target["ip"]:
        return unknown
    port = int(port_text)
    result = {"snapshot": "address_mismatch_verified" if port not in target["ports"] else "address_matches_service",
              "incident": "unresolved", "configured_port": port, "published_ports": target["ports"],
              "workloads": before}
    client = run["client"]
    start, end = time(client["started_at"]), time(client["completed_at"])
    events = {}
    for app in APPS:
        if before[app]["pod"] != run["log_sources"][app]:
            return result
        items = [json.loads(line) for line in run["raw_logs"][app].splitlines() if line.startswith("{")]
        related = [item for item in items if item.get("request_id") == client["request_id"]]
        if any(item["app"] != app or item["pod_uid"] != before[app]["pod_uid"]
               or not start <= time(item["at"]) <= end for item in related):
            return result
        events[app] = related

    def event(app, kind):
        return single([item for item in events[app] if item["event"] == kind])

    def ordered(*records):
        return all(records) and all(time(left["at"]) <= time(right["at"]) for left, right in zip(records, records[1:]))

    def same_call(first, second):
        return all(first.get(k) == second.get(k) for k in ("call_id", "parent_call_id", "host", "port", "path"))

    front_in, front_start, front_out, front_done = (
        event("frontend", kind) for kind in ("inbound_start", "outbound_start", "outbound_result", "inbound_result"))
    if (not ordered(front_in, front_start, front_out, front_done)
            or front_in["path"] != client["path"] or front_done["status"] != client["status"]
            or not same_call(front_start, front_out) or front_out["host"] != before["checkout"]["ip"]):
        return result
    if (front_out["outcome"] in FAILED_CONNECTION and front_out["port"] not in before["checkout"]["ports"]
            and client["status"] == 503 and not events["checkout"]):
        return result | {"incident": "separate_upstream_failure", "observed_call": front_out}
    checkout_in, checkout_start, checkout_out, checkout_done = (
        event("checkout", kind) for kind in ("inbound_start", "outbound_start", "outbound_result", "inbound_result"))
    if (not ordered(front_start, checkout_in, checkout_start, checkout_out, checkout_done, front_out)
            or front_out["port"] not in before["checkout"]["ports"] or front_out["outcome"] != "http_response"
            or checkout_in["parent_call_id"] != front_out["call_id"]
            or checkout_done["parent_call_id"] != front_out["call_id"]
            or not same_call(checkout_start, checkout_out)
            or (checkout_out["host"], checkout_out["port"]) != (host, port)
            or checkout_done["status"] != front_out["status"] or front_out["status"] != client["status"]):
        return result
    if (client["status"] == 503 and port not in target["ports"]
            and checkout_out["outcome"] in FAILED_CONNECTION and not events["catalog"]):
        return result | {"incident": "same_request_mismatched_port", "observed_call": checkout_out}
    catalog_in, catalog_done = event("catalog", "inbound_start"), event("catalog", "inbound_result")
    if (client["status"] == 200 and port in target["ports"] and checkout_out["outcome"] == "http_response"
            and ordered(checkout_start, catalog_in, catalog_done, checkout_out)
            and catalog_in["parent_call_id"] == checkout_out["call_id"]
            and catalog_done["parent_call_id"] == checkout_out["call_id"] and catalog_done["status"] == 200):
        return result | {"incident": "same_request_chain_success", "observed_call": checkout_out}
    return result


def main():
    plan = read(OBS / "plan.json")
    digest = lambda path: sha256(Path(path).read_bytes()).hexdigest()
    need(all(digest(path) == value for path, value in plan["checksums"].items()), "Frozen verification plan changed")
    raw = {name: read(OBS / f"{name}.json") for name, _ in plan["cases"]}
    cases = {name: qualify(run) for name, run in raw.items()}
    expected = {"downstream-before": "same_request_mismatched_port", "upstream-before": "separate_upstream_failure",
                "downstream-after": "same_request_chain_success", "upstream-after": "separate_upstream_failure"}
    need({name: value["incident"] for name, value in cases.items()} == expected, "Actual connection outcomes differ")
    need(len({r["client"]["request_id"] for r in raw.values()}) == 4, "Request identities overlap")
    first = cases["downstream-before"]["workloads"]
    repaired = cases["downstream-after"]["workloads"]
    need(first["frontend"] == repaired["frontend"] and first["catalog"] == repaired["catalog"],
         "The caller or target changed during the repair control")
    need(first["checkout"]["deployment_uid"] == repaired["checkout"]["deployment_uid"]
         and first["checkout"]["service_uid"] == repaired["checkout"]["service_uid"]
         and first["checkout"]["pod_uid"] != repaired["checkout"]["pod_uid"], "Unexpected repair identity")
    before_env, after_env = first["checkout"]["env"], repaired["checkout"]["env"]
    need({k for k in before_env.keys() | after_env.keys() if before_env.get(k) != after_env.get(k)} == {"TARGET_ADDRESS"}
         and first["checkout"]["image"] == repaired["checkout"]["image"], "Recovery changed a different input")
    mismatched = deepcopy(raw["downstream-before"])
    mismatched["client"]["request_id"] = "unrelated-request"
    old = qualify(mismatched)
    need(old["snapshot"] == "address_mismatch_verified" and old["incident"] == "unresolved",
         "An unrelated request acquired an attribution")
    wrong_parent = deepcopy(raw["downstream-before"])
    first_id = raw["downstream-before"]["client"]["request_id"]
    updated = []
    for line in wrong_parent["raw_logs"]["checkout"].splitlines():
        if line.startswith("{") and (item := json.loads(line)).get("request_id") == first_id:
            if item["event"] == "inbound_start":
                item["parent_call_id"] = "unrelated-call"
            line = json.dumps(item)
        updated.append(line)
    wrong_parent["raw_logs"]["checkout"] = "\n".join(updated)
    need(qualify(wrong_parent)["incident"] == "unresolved", "An independent call ID was accepted")
    result = {"cases": cases, "controls": {"wrong_request_id": "unresolved", "wrong_parent_call": "unresolved"},
              "http_status": {name: value["client"]["status"] for name, value in raw.items()}, "model_calls": 0,
              "observations": {name: digest(OBS / f"{name}.json") for name in cases}}
    with (OBS / "verification.json").open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")
    print(json.dumps({"status": result["http_status"], "decisions": expected}, flush=True))


if __name__ == "__main__":
    main()
