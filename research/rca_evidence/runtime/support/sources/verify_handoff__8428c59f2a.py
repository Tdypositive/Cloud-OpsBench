"""Verify a real scheduling handoff and feed its function evidence into ASRS's scope gate."""

from argparse import ArgumentParser
from dataclasses import asdict
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1组件可用性核验"))

import component_availability as component
from run_pairs import require, save, sha


core = component.kernel.core
FAULT = "kube_scheduler_unavailable"


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def utc(raw):
    # PowerShell serializes .NET ticks with seven fractional digits; Kubernetes can supply nanoseconds.
    normalized = re.sub(r"\.(\d+)(?=Z|[+-]\d\d:\d\d$)", lambda part: "." + part[1][:6].ljust(6, "0"), raw)
    value = datetime.fromisoformat(normalized.replace("Z", "+00:00"))
    require(value.tzinfo is not None, "An observation timestamp has no timezone")
    return value


def lease_owner(snapshot, plan):
    left, right = snapshot["lease_before"], snapshot["lease_after"]
    ls, rs = left["spec"], right["spec"]
    for read in (left, right):
        meta = read["metadata"]
        require(f"{meta['namespace']}/{meta['name']}" == plan["lease"] and meta["uid"], "Incorrect election lease")
    identity = ls["holderIdentity"]
    node, delimiter, suffix = identity.partition("_")
    require(delimiter and suffix and node in plan["members"] and ls["leaseDurationSeconds"] > 0
            and ls["leaseDurationSeconds"] == rs["leaseDurationSeconds"], "Unknown or invalid holder identity")
    require(identity == rs["holderIdentity"] and ls["leaseTransitions"] == rs["leaseTransitions"]
            and left["metadata"]["uid"] == right["metadata"]["uid"]
            and ls["acquireTime"] == rs["acquireTime"], "Leadership changed during the assignment")
    lower, upper = utc(ls["renewTime"]), utc(rs["renewTime"])
    require(lower <= upper, "Lease readout went backwards")
    return {"holder": identity, "node": node, "lease_uid": right["metadata"]["uid"],
            "transitions": rs["leaseTransitions"], "renewed_before": lower, "renewed_after": upper,
            "valid_for": timedelta(seconds=rs["leaseDurationSeconds"])}


def scheduling_evidence(snapshot, created, declared, plan):
    lease = lease_owner(snapshot, plan)
    pod = snapshot["pod"]
    meta = pod["metadata"]
    require(not declared["spec"].get("nodeName") and not created["spec"].get("nodeName")
            and pod["spec"].get("nodeName") in plan["members"] and meta["uid"] == created["metadata"]["uid"]
            and meta["namespace"] == created["metadata"]["namespace"] == declared["metadata"]["namespace"] == plan["namespace"]
            and meta["name"] == created["metadata"]["name"] == declared["metadata"]["name"]
            and pod["spec"]["schedulerName"] == created["spec"]["schedulerName"] == declared["spec"]["schedulerName"] == plan["scheduler"]
            and any(row["type"] == "PodScheduled" and row["status"] == "True" for row in pod["status"]["conditions"]),
            "Probe was not observed transitioning from an unbound Pod to its scheduled state")
    events = [row for row in snapshot["events"]["items"] if row.get("reason") == "Scheduled"]
    if not events:
        return None
    require(len(events) == 1, "The probe has ambiguous scheduling events")
    event, = events
    owner = event["involvedObject"]
    controller = event.get("reportingComponent") or event.get("source", {}).get("component")
    reporter = event.get("reportingInstance") or event.get("source", {}).get("host")
    require(owner["kind"] == "Pod" and all(owner[k] == meta[k] for k in ("uid", "namespace", "name"))
            and controller == plan["scheduler"], "The success event is not tied to this Pod and profile")
    valid_reporters = {lease["holder"], lease["node"], f"{controller}-{lease['node']}"}
    require(reporter in valid_reporters, f"Observed event reporter {reporter!r} does not bind to holder {lease['holder']!r}")
    event_time = utc(event.get("eventTime") or event["firstTimestamp"])
    rounded = timedelta(seconds=1)
    created_at = utc(meta["creationTimestamp"])
    require(created_at - rounded <= event_time and lease["renewed_before"] - rounded <= event_time
            <= lease["renewed_after"] + lease["valid_for"], "Probe is outside the matched lease observation window")
    return {"holder": lease["holder"], "node": lease["node"], "lease_uid": lease["lease_uid"],
            "transitions": lease["transitions"], "pod_uid": meta["uid"], "pod_name": meta["name"],
            "assigned_node": pod["spec"]["nodeName"], "event_uid": event["metadata"]["uid"],
            "event_time": event_time.isoformat(), "event_reporter": reporter, "profile": controller}


def availability(rule, original, elected, witnessed_assignment):
    # A current working provider suffices to challenge a total outage. Census completeness is not inferred.
    providers = [{"node": original, "serving": None},
                 {"node": elected, "serving": True if witnessed_assignment else None}]
    receipt = {"component_topology": [{"component": rule.component, "function": rule.function,
                                      "complete": False, "providers": providers}]}
    ledger = core.EvidenceLedger("default")
    # This is the adapter's normalized topology observation, constructed from independently checked raw records.
    ledger.append(core.StepRecord(1, "", "", action_type="tool", action_name="GetClusterConfiguration",
                                   action_input={}, observation=json.dumps(receipt)))
    finding = component.component_scope(ledger, {"fault_object": f"node/{original}", "root_cause": FAULT}, rule)
    return {"normalized_observation": receipt, "finding": asdict(finding)}


def verify(folder):
    names = ("plan", "nodes", "before", "before-created", "before-input", "stopped", "after", "after-created", "after-input")
    files = {name: folder / f"{name}.json" for name in names}
    record = {name: load(path) for name, path in files.items()}
    plan = record["plan"]
    before, after = (scheduling_evidence(record[phase], record[f"{phase}-created"], record[f"{phase}-input"], plan)
                     for phase in ("before", "after"))
    require(before and after and before["pod_uid"] != after["pod_uid"] and before["node"] != after["node"]
            and before["lease_uid"] == after["lease_uid"] and before["transitions"] < after["transitions"],
            "No real handoff with distinct probe Pods was observed")
    original = record["stopped"]["node"]
    require(original == before["node"] and utc(before["event_time"]) - timedelta(seconds=1)
            <= utc(record["stopped"]["stopped_utc"]) < utc(after["event_time"]), "Shutdown is not aligned to the handoff")
    before_state, after_state = ({row["name"]: row["state"] for row in record[phase]["members"]}
                                 for phase in ("before", "after"))
    require(before_state[original]["Running"] is True and after_state[original]["Running"] is False
            and after_state[after["node"]]["Running"] is True, "Container states contradict the observed handoff")

    rule = component.load_rules()[FAULT]
    measured = availability(rule, original, after["node"], after)
    without_event = record["after"] | {"events": {"items": []}}
    loss = scheduling_evidence(without_event, record["after-created"], record["after-input"], plan)
    control = availability(rule, original, lease_owner(without_event, plan)["node"], loss)
    require(measured["finding"]["status"] == "refuted" and control["finding"]["status"] == "unresolved",
            "The gate needs both holder identity and witnessed scheduling to refute total outage")
    sources = {name + ".json": sha(path.read_bytes()) for name, path in files.items()}
    parts = (Path(__file__), Path(component.__file__), component.POLICY, component.KNOWLEDGE, HERE / "run_k3s_handoff.ps1")
    code = {str(path): sha(path.read_bytes()) for path in parts}
    result = {"run": plan["run"], "before": before, "after": after,
              "stopped_instance": {"node": original, "basis": "recorded control-plane container stopped", "running": False},
              "asrs_gate": measured, "without_scheduled_event": control, "raw_files_sha256": sources,
              "code_sha256": code, "model_requests": 0}
    save(folder / "verification.json", result)
    print(json.dumps({"before_node": before["node"], "after_node": after["node"],
                      "gate": measured["finding"]["status"], "without_event": control["finding"]["status"]}))


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("run", type=Path)
    verify(parser.parse_args().run)
