"""Compare automatic and Agent-directed lookup of the same real scheduling event."""

from argparse import ArgumentParser
from copy import deepcopy
from dataclasses import asdict, fields
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Literal

from pydantic import BaseModel, Field

import probe_event_followup as route
import run_masked_pilot as masked
from run_pairs import client, load, require, save, sha
from tools.cloudops import SimpleTool
from verify_handoff import load as load_capture, scheduling_evidence


HERE = Path(__file__).resolve().parent
OUT = HERE / "results" / "event-followup-20261207"
pilot, EVENT_TOOL = route.pilot, route.EVENT_TOOL
r, core, kernel = pilot.r, pilot.core, pilot.kernel
CASE = "s02"
ARMS = ("off", "on")


class EventArgs(BaseModel):
    pod_uid: str = Field(description="Exact UID from a GetProbeScheduling observation.")
    namespace: Literal["default"]


def source():
    original = load(masked.OUT / "tool_views.json")[CASE]
    path = pilot.lab.CASES[CASE]
    files = {stem: path / (stem + ".json") for stem in ("plan", "after", "after-created", "after-input")}
    plan, window, created, spec = (load_capture(files[key]) for key in files)
    proof = scheduling_evidence(window, created, spec, plan)
    names = dict(zip(plan["members"], ("control-a", "control-b", "control-c"), strict=True))
    digest = sha(files["after"].read_bytes())
    require(proof and original["probe"]["uid"] == proof["pod_uid"] and original["probe"]["source_receipt"] == digest,
            "Raw probe and event are not linked to the masked case")
    receipt = {"namespace": plan["namespace"], "pod_uid": proof["pod_uid"], "scheduler": proof["profile"],
               "assigned_node": names[proof["assigned_node"]], "reporting_node": names[proof["node"]],
               "reason": "Scheduled", "event_uid": proof["event_uid"], "event_time": proof["event_time"],
               "lease_uid": proof["lease_uid"], "source_receipt": digest}
    prior = load(masked.OUT / "plan.json")
    require(all(sha(Path(file).read_bytes()) == value for file, value in prior["files"].items()), "Previous frozen inputs changed")
    paths = (*files.values(), Path(__file__), Path(route.__file__), HERE / "预实验协议.md", masked.OUT / "tool_views.json",
             Path(masked.__file__), HERE.parent / "v3.1调度缺证据在线对照/directed_gap.py",
             masked.OUT / CASE / "trace.json", masked.OUT / CASE / "reviews.json", masked.OUT / CASE / "model.jsonl")
    return {"base": original, "event": receipt}, prior["files"] | {str(f): sha(f.read_bytes()) for f in paths}


def registry(inputs):
    result = pilot.registry(inputs["base"])

    def read(pod_uid, namespace):
        if pod_uid != inputs["base"]["probe"]["uid"] or namespace != "default":
            return json.dumps({"matches": 0, "reason": "No matching Pod UID and namespace in this window"})
        return json.dumps(inputs["event"] or {"matches": 0, "reason": "No matched event was returned"})

    result[EVENT_TOOL] = SimpleTool(EVENT_TOOL, "Read a scheduled event for an observed Pod UID. A matching record may identify "
                                     "the instance that performed the assignment or report no matching event.", read, EventArgs)
    return result


def checked():
    plan = load(OUT / "plan.json")
    inputs, digests = source()
    require(digests == plan["files"] and inputs == load(OUT / "tool_views.json") and plan["model"] == kernel.common.SETTINGS,
            "Source records or model settings changed")
    return plan, inputs


def prepare():
    inputs, digests = source()
    OUT.mkdir(parents=True, exist_ok=True)
    require(not any(OUT.iterdir()), "Choose an unused run directory")
    save(OUT / "plan.json", {"case": CASE, "arms": list(ARMS), "files": digests, "proposal": "v3.1",
                            "model": kernel.common.SETTINGS, "settings": asdict(r.Settings())})
    save(OUT / "tool_views.json", inputs)


def archived_fixture(inputs, *, enabled=True, tools_left=16, model_left=24):
    folder = masked.OUT / CASE
    trace, reviews = load(folder / "trace.json"), load(folder / "reviews.json")
    original, = reviews
    lines = [json.loads(line) for line in (folder / "model.jsonl").read_text(encoding="utf-8").splitlines()]
    reply = lines[original["review_attempts"][0]["model_call"] - 1]
    records = []

    def review(_prompt):
        records.append(reply)
        return {"text": reply["text"]}

    model = SimpleNamespace(records=records, generate=review)
    agent = SimpleNamespace(remaining=model_left, model=model)
    state = core.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                           max_steps=30, current_step=original["round"] - 1)
    ledger = core.EvidenceLedger("default")
    keys = {field.name for field in fields(core.StepRecord)}
    for raw in trace["steps"]:
        if raw["step_id"] < original["round"] and raw["action_type"] == "tool":
            ledger.append(core.StepRecord(**({"prompt": "", "raw_model_output": ""} | {k: v for k, v in raw.items() if k in keys})))
    settings = r.Settings(tools=len(ledger.entries) + tools_left)
    available = registry(inputs)
    tools = r.BudgetedTools(available, ledger, state, settings)
    tools.receipts.extend({"tool": row["tool"], "arguments": row["args"]} for row in ledger.entries)
    start = tools.calls
    hooks = route.FollowupASRS(ledger, tools, agent, available, core.render_tools_description(available), rules=pilot.runtime.component.load_rules(),
                              settings=settings, review_model=model, automatic=enabled)
    draft = original["draft"]
    output = hooks.after_action(state, core.StepRecord(original["round"], "", "", action_type="submit", action_name="Submit",
                                                       action_input=draft, final_answer=json.dumps(draft)))
    event, = hooks.events
    require(len(records) == 1 and event["verdict"] == "supported" and output.action_type != "submit",
            "Fixture must preserve the model verdict and require a fresh draft")
    return {"fixture_tool_reads": tools.calls - start, "decision": event["decision"],
            "after": event.get("scope_after_followup"), "followup": event.get("unified_followups", []),
            "pending": hooks.pending}


def verify():
    _, inputs = checked()
    wrong = deepcopy(inputs)
    wrong["event"]["pod_uid"] = "00000000-0000-0000-0000-000000000001"
    tests = {"matched": archived_fixture(inputs), "disabled": archived_fixture(inputs, enabled=False),
             "missing": archived_fixture(inputs | {"event": None}), "wrong_uid": archived_fixture(wrong),
             "tool_budget": archived_fixture(inputs, tools_left=0), "model_budget": archived_fixture(inputs, model_left=1)}
    for name, case in tests.items():
        require(case["fixture_tool_reads"] == int(name in {"matched", "missing", "wrong_uid"}), "Fixture query accounting differs")
        require(case["decision"] == ("continue" if name == "matched" else "abstain"), "Unexpected decision in " + name)
    require(tests["matched"]["after"]["status"] == "supported" and tests["matched"]["pending"], "Matched evidence did not close the gap")
    require(all(tests[name]["after"]["status"] == "unresolved" for name in ("missing", "wrong_uid")), "Unbound event widened scope")
    save(OUT / "fixture.json", {"tests": tests, "new_model_calls": 0, "fixture_backend": "archived event"})


def run(arm, inputs, settings, sdk):
    folder = OUT / arm
    folder.mkdir(exist_ok=False)
    available = registry(inputs)
    description = core.render_tools_description(available)
    state = core.CaseState("case", "boutique", pilot.QUESTION, max_steps=settings.models, metadata={"namespace": "default"})
    ledger = core.EvidenceLedger("default")
    parser = core.OutputParser()
    tools = r.BudgetedTools(available, ledger, state, settings)
    model = core.BudgetModel(r.with_token_limit(sdk, settings.diagnostic_tokens), state, folder / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    hooks = route.FollowupASRS(ledger, tools, agent, available, description, rules=pilot.runtime.component.load_rules(),
                              settings=settings, review_model=r.ReviewView(model, sdk, settings), automatic=arm == "on")
    context = pilot.LabContext(hooks, description)
    skills = core.SymptomDagRegistry({}, {})
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    return kernel.finish(folder, CASE, settings, state, parser, model, tools, ledger, hooks, context)


def online():
    plan, inputs = checked()
    require((OUT / "fixture.json").is_file(), "Complete the local guard tests before model calls")
    with client() as sdk:
        for arm in plan["arms"]:
            result = run(arm, inputs, r.Settings(**plan["settings"]), sdk)
            print(json.dumps({"arm": arm, "status": result["status"], "tools": result["tools"],
                              "model_calls": result["model_calls"]}), flush=True)


def score():
    plan, _ = checked()
    arms = {}
    for arm in plan["arms"]:
        folder = OUT / arm
        result, reviews, queries, ledger = (load(folder / (name + ".json")) for name in ("result", "reviews", "queries", "ledger"))
        model = [json.loads(line) for line in (folder / "model.jsonl").read_text(encoding="utf-8").splitlines()]
        reads = [row for row in ledger if row["tool"] == EVENT_TOOL]
        require(result["settings"] == plan["settings"] and len(model) == result["model_calls"] and len(queries) == result["tools"]
                and all(row["status"] == "received" for row in model), "Run differs from the budget, settings, or API requirements")
        require(all(any(row["observation_sha256"] == query["observation_sha256"] and row["args"] == query["arguments"]
                        and query["tool"] == EVENT_TOOL for query in queries) for row in reads), "Event was not an actual query")
        require(arm == "on" or not any(row["step"] < 0 for row in reads), "Automatic lookup crossed the switch")
        rank_one = result["predictions"][0] if result["predictions"] else {}
        arms[arm] = {"runtime": result, "correct": rank_one.get("root_cause") == pilot.AVAILABLE
                     and rank_one.get("fault_object") == pilot.TARGET, "event_reads": reads,
                     "review_decisions": [row["decision"] for row in reviews],
                     "followup_scopes": [row["scope_after_followup"]["status"] for row in reviews if "scope_after_followup" in row]}
    save(OUT / "summary.json", arms)
    print(json.dumps(arms, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "verify", "online", "score"))
    {"prepare": prepare, "verify": verify, "online": online, "score": score}[parser.parse_args().phase]()
