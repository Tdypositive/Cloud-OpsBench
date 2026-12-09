"""Replay the real drafts and review decisions while withholding one proof obligation."""

from dataclasses import fields, replace
import json
from pathlib import Path
from types import SimpleNamespace

import run_scheduler_pilot as pilot
from run_pairs import load, require, save, sha


core = pilot.core


def masked_observation(case, step):
    if step.action_name == "GetClusterConfiguration":
        value = json.loads(step.observation)
        row, = value["component_topology"]
        if case == "s01":
            require(row["complete"] is True, "Missing affirmative census evidence")
            row["complete"] = False
        else:
            require(any(node["serving"] is True for node in row["providers"]), "Missing observed working provider")
            for node in row["providers"]:
                node["serving"] = None
        return replace(step, observation=json.dumps(value))
    if case == "s02" and step.action_name == "GetProbeScheduling":
        value = json.loads(step.observation)
        value["scheduled_event_for_same_uid_reporter"] = None
        return replace(step, observation=json.dumps(value))
    return step


def replay(case, mask):
    path = pilot.OUT / case
    trace = load(path / "trace.json")
    original, = load(path / "reviews.json")
    rows = [json.loads(line) for line in (path / "model.jsonl").read_text(encoding="utf-8").splitlines()]
    reply = rows[original["review_attempts"][0]["model_call"] - 1]
    submit = original["round"]
    source_steps = [step for step in trace["steps"] if step["step_id"] < submit and step["action_type"] == "tool"]
    ledger = core.EvidenceLedger("default")
    seen = []
    for record in source_steps:
        kwargs = {item.name: record[item.name] for item in fields(core.StepRecord) if item.name in record}
        step = core.StepRecord(**({"prompt": "", "raw_model_output": ""} | kwargs))
        changed = masked_observation(case, step) if mask else step
        if changed != step:
            seen.append(step.step_id)
        ledger.append(changed)
    calls = []

    def review(prompt):
        require(not calls and (mask or sha(prompt.encode()) == reply["prompt_sha256"]), "Original review prompt cannot be reconstructed")
        calls.append(reply)
        return {"text": reply["text"]}

    model = SimpleNamespace(records=calls, generate=review)
    settings = pilot.r.Settings(**load(pilot.OUT / "plan.json")["settings"])
    agent = SimpleNamespace(model=model, remaining=settings.models - reply["round"])
    tools = SimpleNamespace(calls=len(source_steps), remaining=settings.tools - len(source_steps))
    registry = pilot.registry(load(pilot.OUT / "tool_views.json")[case])
    state = core.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                           max_steps=settings.models, current_step=submit - 1)
    hooks = pilot.LabASRS(ledger, tools, agent, registry, core.render_tools_description(registry), rules=pilot.runtime.component.load_rules(),
                          settings=settings, review_model=model)
    draft = original["draft"]
    output = hooks.after_action(state, core.StepRecord(submit, "", "", action_type="submit", action_name="Submit",
                                                      action_input=draft, final_answer=json.dumps(draft)))
    event, = hooks.events
    require(len(calls) == 1 and event["verdict"] == original["verdict"] == "supported", "Archived review no longer parses")
    require((output.action_type == "submit") == (event["decision"] == "accept"), "Decision and emitted output disagree")
    return {"masked_observation_steps": seen, "scope": event["scope_finding"], "decision": event["decision"],
            "unchanged_model_verdict": event["verdict"], "accepted_summary": event.get("submitted_evidence_summary")}


def main():
    runs = {case: {"original": replay(case, False), "missing_required_proof": replay(case, True)} for case in pilot.CASES}
    for pair in runs.values():
        require(pair["original"]["decision"] == "accept" and pair["missing_required_proof"]["decision"] == "abstain"
                and pair["missing_required_proof"]["scope"]["status"] == "unresolved", "The gate did not respond to missing proof")
    plan = load(pilot.OUT / "plan.json")
    require(all(sha(Path(path).read_bytes()) == digest for path, digest in plan["files"].items()), "Online inputs changed")
    save(pilot.OUT / "evidence_removal_replay.json", {"replays": runs, "new_model_requests": 0, "new_tool_calls": 0})
    print(json.dumps({case: {name: row["decision"] for name, row in pair.items()} for case, pair in runs.items()}))


if __name__ == "__main__":
    main()
