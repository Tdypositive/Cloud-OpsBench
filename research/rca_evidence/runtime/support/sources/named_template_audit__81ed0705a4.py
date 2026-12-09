"""Recover a missing workload declaration from a bound refused connection."""

import json
from dataclasses import asdict, fields, replace
from pathlib import Path

import run_resource_quota as pilot
from claim_review import select_check
from evidence_ledger import deployment_manifest
from observed_request import observed_failed_calls
from quota_scope import observations
from quota_by_dimension import POD_QUOTA, quota_by_dimension
from run_pilot import field, label_map, named
from runtime.contracts import SYSTEM_VALID_SERVICES
from types import SimpleNamespace


def missing_template(ledger):
    records = observations(ledger)
    records["question"] = SimpleNamespace(id="question", snapshot_id="single_observed_snapshot",
                                          status="recorded", arguments={}, tool="Incident")
    calls = observed_failed_calls(records, ledger.namespace)
    services = {event["service"] for event in calls}
    if len(services) != 1:
        return None
    service, = services
    manifest_refs = [e for e in records.values() if e.tool == "DescribeResource"
                     and e.arguments.get("resource_type") in ("service", "services", "svc")
                     and e.arguments.get("name") == service and e.arguments.get("namespace") == ledger.namespace]
    if not manifest_refs or len({r.text for r in manifest_refs}) != 1:
        return None
    fact = manifest_refs[-1]
    selector = label_map(field(fact.text, "Selector"))
    app = (selector or {}).get("app")
    if (not named(fact.text, ledger.namespace, service) or app not in SYSTEM_VALID_SERVICES["boutique"]
            or any(e.tool == "GetAppYAML" and e.arguments.get("app_name") == app for e in records.values())):
        return None
    return {"service": service, "selector": selector,
            "failed_call_steps": sorted({e["log_observation"] for e in calls if e["service"] == service}),
            "check": {"tool": "GetAppYAML", "arguments": {"app_name": app}, "basis": fact.id,
                      "supports": "The declared Deployment template matches the observed Service selector.",
                      "challenges": "The named template does not establish the selected workload."}}


def archived_step(raw):
    values = {f.name: raw[f.name] for f in fields(pilot.core.StepRecord) if f.name in raw}
    return pilot.core.StepRecord(**({"prompt": "", "raw_model_output": ""} | values))


def audit():
    folder = pilot.OUT / "fresh-pod-quota-20261207"
    plan = pilot.checked(folder)
    trace_file = folder / "live/trace.json"
    trace = pilot.load(trace_file)
    snap = pilot.core.Snapshot(pilot.core.SOURCE, plan["case"])
    ledger = pilot.core.EvidenceLedger(snap.namespace)
    seen = []
    routed = None
    for row in trace["steps"]:
        if row["action_type"] != "tool":
            continue
        step = archived_step(row)
        ledger.append(step)
        seen.append(step)
        routed = missing_template(ledger)
        if routed:
            break
    pilot.require(routed and step.step_id == 7, "The captured discovery checkpoint did not reproduce")
    retained = pilot.core.EvidenceLedger(snap.namespace)
    for prior in seen:
        sample = prior
        if prior.action_name == "GetErrorLogs":
            sample = replace(prior, observation=prior.observation.replace("connect: connection refused", "other text"))
        retained.append(sample)
    pilot.require(missing_template(retained) is None, "Without an observed call match the route must be absent")

    from controller_route_audit import next_controller_check

    traces = []

    def check(expected):
        proposed, _ = select_check([expected], ledger, snap.registry)
        pilot.require(proposed, "The derived check could not be bound back to observations")
        args = proposed["arguments"]
        observation = snap.executor.execute(proposed["tool"], args)
        index = max(e["step"] for e in ledger.entries)+1
        ledger.append(pilot.core.StepRecord(index, "", "", action_type="tool", action_name=proposed["tool"],
                      action_input=args, observation=observation.get("observation"), error=observation.get("error")))
        traces.append({"action": proposed, "evidence": ledger.entries[-1], "raw": observation["observation"]})
        return observation["observation"]

    template = check(routed["check"])
    spec = deployment_manifest(template, snap.namespace, routed["check"]["arguments"]["app_name"])
    labels = (spec or {}).get("template", {}).get("metadata", {}).get("labels", {})
    pilot.require(all(labels.get(k) == v for k, v in routed["selector"].items()), "Observed workload selector does not match template")
    for _ in range(2):
        proposed = next_controller_check(ledger)
        pilot.require(proposed, "No next controller check from the bound template")
        check(proposed)
    candidate = {"fault_object": f"namespace/{snap.namespace}", "root_cause": POD_QUOTA}
    result = quota_by_dimension(ledger, candidate)
    pilot.require(result.status == "supported" and len(seen) + len(traces) <= plan["settings"]["tools"],
                  "The reachable Pod quota evidence did not close or budgets differ")
    pilot.save(folder / "named_template_audit.json", {"case": plan["case"], "prefix_step": seen[-1].step_id,
               "frozen_live_trace_sha256": pilot.sha(trace_file.read_bytes()), "first_route": routed, "actions": traces,
               "scope": asdict(result), "new_tool_calls": len(traces), "new_model_calls": 0,
               "no_call_target": "no_route"})
    print(json.dumps({"prefix": seen[-1].step_id, "scope": result.status,
                      "actions": [r["action"]["tool"] for r in traces]}, ensure_ascii=False))


if __name__ == "__main__":
    audit()
