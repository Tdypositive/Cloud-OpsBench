"""Verify closed-lab outage evidence and its separation from same-request recovery."""

from argparse import ArgumentParser
from datetime import timedelta
import json
from pathlib import Path
from types import SimpleNamespace
import sys

import runtime_component_scope as runtime


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1调度接替真实证据"))

from verify_handoff import FAULT, require, sha, utc


core, settings_type = runtime.component.kernel.core, runtime.component.kernel.r.Settings


def runtime_members(reading, plan):
    members = {row["node"]: row for row in reading["members"]}
    require(set(members) == set(plan["members"]) and len(members) == len(reading["members"]), "Runtime roster is incomplete")
    require({row["image"] for row in members.values()} == {plan["image_id"]}, "Container image differs from experiment plan")
    require([node for node in plan["members"] if not members[node]["disable_scheduler"]] == plan["expected_enabled_members"],
            "Actual provider setup differs from the plan")
    return members


def scheduled_events(reading):
    return [event for event in reading["events"]["items"]
            if event.get("reason") in {"Scheduled", "FailedScheduling"}]


def verify_observations(records):
    plan, before, down, first, last, pre_restart, recovery, probe = (records[key] for key in
        ("plan", "before", "stopped", "pending-first", "pending-last", "before-restart", "recovered", "probe"))
    (provider,) = plan["expected_enabled_members"]
    others = set(plan["members"]) - {provider}
    require(probe["api_observer"] in others and {node["metadata"]["name"] for node in before["nodes"]["items"]} == set(plan["members"]),
            "API observer or closed cluster census is inconsistent")
    for pod in before["inventory"]["items"]:
        assets = (pod["metadata"]["name"], *(unit.get("image", "") for unit in pod["spec"]["containers"]))
        require(not any("scheduler" in asset for asset in assets), "An additional in-cluster scheduler is present")
    initial, stopped, hold, resumed = (runtime_members(read, plan) for read in
                                      (before["runtime"], down, pre_restart, recovery["runtime"]))
    for member in plan["members"]:
        chain = [row[member] for row in (initial, stopped, hold, resumed)]
        require(len({row["id"] for row in chain}) == 1, "A container identity changed during the experiment")
        expected = [True, False, False, True] if member == provider else [True] * 4
        require([row["state"]["Running"] for row in chain] == expected, "Provider availability did not follow the phases")
        if member in others:
            require(len({row["state"]["StartedAt"] for row in chain}) == 1, "A surviving API member restarted")

    uid = probe["created"]["metadata"]["uid"]
    name = probe["requested"]["metadata"]["name"]
    started = utc(resumed[provider]["state"]["StartedAt"])
    finished = utc(stopped[provider]["state"]["FinishedAt"])
    require(finished <= utc(first["started_utc"]) <= utc(first["finished_utc"])
            < utc(last["started_utc"]) <= utc(last["finished_utc"]) <= started, "Pending reads are outside the confirmed stop window")
    span = (utc(last["started_utc"]) - utc(first["finished_utc"])).total_seconds()
    require(span >= plan["observation_seconds"] and not probe["requested"]["spec"].get("nodeName")
            and not probe["created"]["spec"].get("nodeName"), "The unbound-probe wait was not completed")
    lease_name = plan["lease"]
    lease_records = (before["lease"], first["lease"], last["lease"], recovery["lease"])
    for lease in lease_records:
        meta = lease["metadata"]
        require(f"{meta['namespace']}/{meta['name']}" == lease_name and meta["uid"] == lease_records[0]["metadata"]["uid"]
                and lease["spec"]["holderIdentity"].startswith(provider + "_"), "The expected lease or exact provider is missing")
    before_lease, first_lease, last_lease, recovery_lease = (row["spec"] for row in lease_records)
    require(first_lease["renewTime"] == last_lease["renewTime"]
            and utc(last_lease["renewTime"]) + timedelta(seconds=last_lease["leaseDurationSeconds"]) < utc(last["finished_utc"])
            and before_lease["holderIdentity"] == last_lease["holderIdentity"] != recovery_lease["holderIdentity"]
            and utc(recovery_lease["acquireTime"]) + timedelta(seconds=1) >= started, "The outage or new tenure was not witnessed")

    for reading in (first, last, recovery):
        pod = reading["pod"]
        meta = pod["metadata"]
        require(reading["api_ready"] is True and meta["uid"] == uid and meta["name"] == name
                and meta["namespace"] == plan["namespace"] and pod["spec"]["schedulerName"] == plan["scheduler"],
                "API readiness, same Pod UID or scheduler profile failed validation")
    for reading in (first, last):
        pod = reading["pod"]
        require(pod["status"]["phase"] == "Pending" and not pod["spec"].get("nodeName") and not scheduled_events(reading),
                "The probe had already been assigned or attempted during the no-provider window")
    event, = scheduled_events(recovery)
    owner = event["involvedObject"]
    pod = recovery["pod"]
    event_time = utc(event.get("eventTime") or event["firstTimestamp"])
    require(event["reason"] == "Scheduled" and owner["kind"] == "Pod" and owner["uid"] == uid and owner["name"] == name
            and owner["namespace"] == plan["namespace"] and event.get("reportingComponent") == plan["scheduler"]
            and event.get("reportingInstance") == f"{plan['scheduler']}-{provider}"
            and utc(recovery_lease["acquireTime"]) - timedelta(seconds=1) <= event_time <= utc(recovery["finished_utc"])
            and pod["spec"]["nodeName"] in plan["members"] and any(
                condition["type"] == "PodScheduled" and condition["status"] == "True"
                for condition in pod["status"]["conditions"]), "Recovery event does not bind to the same Pod and restarted authority")
    return {"provider": provider, "pod_uid": uid, "probe_name": name, "pending_window_seconds": span,
            "stopped_at": finished.isoformat(), "restarted_at": started.isoformat(),
            "assignment_at": event_time.isoformat(), "assigned_node": pod["spec"]["nodeName"],
            "event_uid": event["metadata"]["uid"], "reporting_instance": event["reportingInstance"],
            "old_lease_holder": last_lease["holderIdentity"], "new_lease_holder": recovery_lease["holderIdentity"]}


def gate(rule, facts, file_hashes, *, complete, serving=None):
    node = facts["provider"]
    roster = {"component_topology": [{"component": rule.component, "function": rule.function, "complete": complete,
                                      "providers": [{"node": node, "serving": serving}]}],
              "source_receipts": {name: file_hashes[name] for name in ("plan.json", "before.json", "before-restart.json")}}
    reading = {"node": node, "component": rule.component, "state": "stopped", "source_receipt": file_hashes["stopped.json"]}
    ledger = core.EvidenceLedger("default")
    for step, tool, arguments, raw in ((1, "GetClusterConfiguration", {}, roster),
                                      (2, runtime.RUNTIME_TOOL, {"node": node, "component": rule.component}, reading)):
        ledger.append(core.StepRecord(step, "", "", action_type="tool", action_name=tool, action_input=arguments,
                                      observation=json.dumps(raw)))
    calls = []

    def supported_review(_prompt):
        calls.append({"round": 1, "finish_reason": "stop"})
        return {"text": json.dumps({"verdict": "supported", "candidate_id": "C1", "evidence_ids": ["E2.0"]})}

    model = SimpleNamespace(records=calls, generate=supported_review)
    agent = SimpleNamespace(model=model, remaining=28)
    tools = SimpleNamespace(calls=2, remaining=18)
    hook = runtime.RuntimeComponentASRS(ledger, tools, agent, {}, "", settings=settings_type(), review_model=model,
                                          controller_route=False, template_route=False, workload_route=False,
                                          component_rules={FAULT: rule})
    state = core.CaseState("lab", "boutique", "Assess default scheduling during the observed stop window.",
                           metadata={"namespace": "default"}, max_steps=30, current_step=2)
    draft = {"top_3_predictions": [{"rank": rank, "root_cause": cause, "fault_object": f"node/{node}"}
                                   for rank, cause in enumerate((FAULT, "cpu_capacity_mismatch", "memory_capacity_mismatch"), 1)],
             "key_evidence_summary": "Candidate to be verified against the recorded provider receipts."}
    output = hook.after_action(state, core.StepRecord(3, "", "", action_type="submit", action_name="Submit",
                                                     action_input=draft, final_answer=json.dumps(draft)))
    event, = hook.events
    require(len(calls) == 1 and event["verdict"] == "supported", "Fixed review input failed validation")
    require((output.action_type == "submit") == (event["decision"] == "accept"), "Submission bypassed the gate")
    return {"finding": event["scope_finding"], "decision": event["decision"],
            "final": output.action_input if output.action_type == "submit" else None,
            "review_input": "fixed_supported_fixture",
            "normalized_tool_observations": [{"entry": entry, "observation": json.loads(step.observation)}
                                             for entry, step in zip(ledger.entries, ledger.steps, strict=True)]}


def verify(folder):
    stems = ("plan", "before", "stopped", "probe", "pending-first", "pending-last", "before-restart", "recovered")
    paths = {stem: folder / f"{stem}.json" for stem in stems}
    file_hashes = {path.name: sha(path.read_bytes()) for path in paths.values()}
    records = {stem: json.loads(path.read_text(encoding="utf-8")) for stem, path in paths.items()}
    facts = verify_observations(records)
    rule = runtime.component.load_rules()[FAULT]
    closed = gate(rule, facts, file_hashes, complete=True)
    unbounded = gate(rule, facts, file_hashes, complete=False)
    conflict = gate(rule, facts, file_hashes, complete=True, serving=True)
    require(closed["finding"]["status"] == "supported" and unbounded["finding"]["status"] == "unresolved",
            "The ASRS gate did not distinguish complete roster evidence from a partial census")
    require(conflict["finding"]["status"] == "competing", "Conflicting runtime and serving evidence was accepted")
    require(closed["decision"] == "accept" and unbounded["decision"] == "abstain" and conflict["decision"] != "accept",
            "Stopping decisions do not enforce provider scope")
    code = (Path(__file__), Path(runtime.__file__), HERE / "capture_outage.py", HERE / "预实验协议.md",
            Path(runtime.component.__file__), runtime.component.POLICY, runtime.component.KNOWLEDGE)
    result = {"experiment": records["plan"]["run"], "observed": facts, "complete_roster": closed,
              "same_receipts_without_census_completeness": unbounded,
              "constructed_conflict_control": conflict,
              "raw_files_sha256": file_hashes, "code_sha256": {str(path): sha(path.read_bytes()) for path in code},
              "model_requests": 0}
    with (folder / "verification.json").open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"pending_window_seconds": facts["pending_window_seconds"], "same_uid": facts["pod_uid"],
                      "closed": closed["finding"]["status"], "partial": unbounded["finding"]["status"]}))


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("run", type=Path)
    verify(parser.parse_args().run)
