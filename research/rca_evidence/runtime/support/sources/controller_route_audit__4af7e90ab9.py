"""Use the real failed-call prefix to derive and verify a controller route."""

import json
from dataclasses import asdict, fields, replace
from pathlib import Path
from types import SimpleNamespace

import run_v31_r2 as pilot
from claim_review import select_check
from creation_failure import observed_creation
from observed_request import observed_failed_calls
from quota_scope import CPU_QUOTA, observations, quota_finding


def next_controller_check(ledger):
    records = observations(ledger)
    records["question"] = SimpleNamespace(snapshot_id="single_observed_snapshot", status="recorded",
                                          tool="Incident", arguments={}, id="question")
    calls = observed_failed_calls(records, ledger.namespace)
    services = {call["service"] for call in calls if call["matching_workload_template_observations"]}
    if len(services) != 1:
        return None
    service, = services
    bound = [call for call in calls if call["service"] == service and call["matching_workload_template_observations"]]
    declaration_refs = sorted({ref for call in bound for ref in call["matching_workload_template_observations"]})
    if not any(row.tool == "DescribeResource" and row.arguments.get("resource_type") in ("deployments", "deployment")
               and row.arguments.get("name") == service for row in records.values()):
        check = {"tool": "DescribeResource", "arguments": {"resource_type": "deployment", "namespace": ledger.namespace,
                                                          "name": service}, "basis": declaration_refs[-1],
                 "supports": "The bound Deployment shows an active controller or a creation failure.",
                 "challenges": "The Deployment is available or has a different observed state."}
        return check
    current = observed_creation(records, "single_observed_snapshot", ledger.namespace, service)
    if not current or any(row.tool == "DescribeResource" and row.arguments.get("resource_type") in ("replicaset", "replicasets")
                          and row.arguments.get("name") == current["replicaset"] for row in records.values()):
        return None
    return {"tool": "DescribeResource", "arguments": {"resource_type": "replicaset", "namespace": ledger.namespace,
                                                       "name": current["replicaset"]},
            "basis": current["deployment_observation"],
            "supports": "The active ReplicaSet records the reason for its failed creation attempts.",
            "challenges": "The ReplicaSet scope or creation rejection differs from the Deployment observation."}


def unpack(row):
    data = {f.name: row[f.name] for f in fields(pilot.core.StepRecord) if f.name in row}
    return pilot.core.StepRecord(**({"prompt": "", "raw_model_output": ""} | data))


def audit():
    root = pilot.OUT / "quota-live-20261206"
    pilot.checked(root)
    old_path = pilot.prior.NATIVE / "trace.json"
    captured = pilot.load(old_path)
    live_path = root / "live/trace.json"
    live = pilot.load(live_path)
    states = [unpack(step) for step in live["steps"] if step["step_id"] <= 8 and step["action_type"] == "tool"]
    ledger = pilot.core.EvidenceLedger("boutique")
    for item in states:
        ledger.append(item)
    snapshot = pilot.core.Snapshot(pilot.core.SOURCE, "boutique/admission/19")
    proof = []
    for index in range(2):
        proposed = next_controller_check(ledger)
        chosen, _ = select_check([proposed], ledger, snapshot.registry)
        pilot.require(bool(chosen), "No source-bound controller check")
        tool, args = chosen["tool"], chosen["arguments"]
        original = next(unpack(row) for row in captured["steps"] if row["action_name"] == tool
                        and pilot.core.action_key(tool, row["action_input"]) == pilot.core.action_key(tool, args))
        recorded = replace(original, step_id=max(e["step"] for e in ledger.entries)+1)
        ledger.append(recorded)
        proof.append({"action": chosen, "archived_source_step": original.step_id, "evidence": ledger.entries[-1]})
    found = quota_finding(ledger, {"root_cause": CPU_QUOTA, "fault_object": "namespace/boutique"})
    pilot.require(found.status == "supported", "Selected archive observations did not qualify")
    unrelated = pilot.core.EvidenceLedger("boutique")
    for item in states:
        step = item
        if item.action_name == "GetResources" and item.action_input.get("resource_type") == "services":
            originals = [token for token in item.observation.split() if token.startswith("10.")]
            ip, = originals
            step = replace(item, observation=item.observation.replace(ip, "10.0.0.1"))
        unrelated.append(step)
    pilot.require(next_controller_check(unrelated) is None, "Wrong Service IP created a controller route")
    pilot.save(root / "controller_route_audit.json", {"prefix_through": 8, "actual_tool_calls": 0, "model_calls": 0,
        "live_trace_sha256": pilot.sha(live_path.read_bytes()), "archived_trace_sha256": pilot.sha(old_path.read_bytes()),
        "replayed_checks": proof, "scope": asdict(found), "unrelated_service_ip": "no_route"})
    print(json.dumps({"first_action": proof[0]["action"]["arguments"], "second_action": proof[1]["action"]["arguments"],
                      "scope": found.status}, ensure_ascii=False))


if __name__ == "__main__":
    audit()
