"""Replay the original supported reviews through the old and extended stopping hooks."""

import argparse
from dataclasses import fields
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
STUDY = HERE.parents[1]
BASE = STUDY / "CDEA嵌入Agent"
PREVIOUS = HERE.parent / "新案例同覆盖停止预实验/results"
SOURCE = Path("D:/RCA/data/Cloud-OpsBench")
OUT = HERE / "results"
CONTROLS = ("enough_balance", "missing_node", "insufficient_budget")

sys.path[:0] = [str(BASE), str(STUDY), str(SOURCE / "agents/cloudops_skill_agent")]
from run_pairs import DEFAULT_TOOL_LIMIT, Snapshot, load, require, save
from claim_integration import SnapshotTools
from evidence_ledger import EvidenceLedger
from numbered_integration import NumberedReviewHooks
from runtime.core import CaseState, StepRecord, ToolExecutor
from scheduling_followup import SchedulingFollowupHooks
from scope_gate import assess_scope
from tools.cloudops import render_tools_description


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare():
    previous = load(PREVIOUS / "summary.json")
    jobs = [{"case": row["case"], "accepted_review": row["shared_pool"], "historic_accept": row["scope_accepts"]}
            for row in previous["cases"]]
    inputs = {str(path): digest(path) for path in (Path(__file__), HERE / "scheduling_followup.py",
              HERE / "预实验协议.md", PREVIOUS / "summary.json", PREVIOUS / "plan.json", BASE / "scope_gate.py",
              BASE / "numbered_integration.py", BASE / "selector_joint_policy.py", BASE / "claim_review.py",
              BASE / "evidence_ledger.py", STUDY / "CDEA统一选查/selection.py", STUDY / "run_pilot.py",
              SOURCE / "agents/cloudops_skill_agent/tools/snapshot.py",
              SOURCE / "agents/cloudops_skill_agent/tools/cloudops.py")}
    for row in previous["cases"]:
        for path, expected in row["artifact_hashes"].items():
            require(digest(Path(path)) == expected, "Archived experiment artifact changed")
            inputs[path] = expected
        folder = SOURCE / "benchmark" / row["case"]
        for p in (folder / "metadata.json", folder / "tool_cache.json", folder / "raw_data/k8s_states.json"):
            inputs[str(p)] = digest(p)
    OUT.mkdir(exist_ok=True)
    save(OUT / "plan.json", {"jobs": jobs, "inputs": inputs, "controls": CONTROLS, "new_model_calls": 0})


class FrozenReview:
    def __init__(self, path):
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        require(len(records) == 1, "Expected one archived review")
        self.record, = records
        self.records = []

    def generate(self, prompt):
        require(not self.records and sha256(prompt.encode()).hexdigest() == self.record["prompt_sha256"],
                "Review prompt differs from the archived request")
        self.records.append(self.record)
        return {"text": self.record["text"]}


def run(case, source_row, variant):
    folder = PREVIOUS / case.replace("/", "_")
    trace = load(folder / "native/trace.json")
    archive_submit = next(step for step in trace["steps"] if step["action_type"] == "submit" and not step["error"])
    evidence = EvidenceLedger(trace["metadata"]["namespace"])
    prefix = [step for step in trace["steps"] if step["step_id"] < archive_submit["step_id"]]
    for step in prefix:
        if step["action_type"] == "tool":
            evidence.append(SimpleNamespace(**step))

    state = CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                      current_step=archive_submit["step_id"] - 1, max_steps=30)
    snapshot = Snapshot(SOURCE, case)
    backend = ToolExecutor(snapshot.registry)
    prefix_tools = source_row["native"]["tool_calls"]
    review = FrozenReview(folder / "review.jsonl")
    agent = SimpleNamespace(model=review, remaining=30 - source_row["model_calls"])
    actual_tools = 0

    def execute(tool, args):
        nonlocal actual_tools
        actual_tools += 1
        return backend.execute(tool, args)

    if variant in CONTROLS:
        states = load(SOURCE / "benchmark" / case / "raw_data/k8s_states.json")

        def execute(tool, args):
            if variant == "missing_node":
                return {"observation": "Error: Snapshot node detail is not recorded.", "error": None}
            key = f"kubectl describe nodes {args['name']} -n {args['namespace']}"
            raw = states[key]
            if variant == "enough_balance":
                raw, count = re.subn(r"(?m)^([ \t]+memory[ \t]+)\S+([ \t]+\(\d+%\))", r"\g<1>100Mi\g<2>",
                                     raw, count=1)
                require(count == 1, "Failed to change request balance fixture")
            return {"observation": raw, "error": None}

    tools = SnapshotTools(SimpleNamespace(execute=execute), state, evidence, snapshot.registry)
    tools.calls = prefix_tools
    args = (evidence, tools, agent, snapshot.registry, render_tools_description(snapshot.registry))
    if variant == "historical":
        hooks = NumberedReviewHooks(*args, review_model=review, scope_assessor=assess_scope)
    else:
        limit = prefix_tools + 1 if variant == "insufficient_budget" else DEFAULT_TOOL_LIMIT
        hooks = SchedulingFollowupHooks(*args, review_model=review, tool_limit=limit)
    submit = {field.name: archive_submit[field.name] for field in fields(StepRecord) if field.name in archive_submit}
    submit["prompt"] = ""
    result = hooks.after_action(state, StepRecord(**submit))
    require(len(review.records) == 1 and tools.calls <= DEFAULT_TOOL_LIMIT, "Changed review or tool budget")
    event, = hooks.events
    return {"case": case, "variant": variant, "accepted": result.action_type == "submit",
            "actual_snapshot_tools": actual_tools, "charged_tools": tools.calls - prefix_tools, "event": event}


def verify():
    plan = load(OUT / "plan.json")
    require(all(digest(Path(path)) == expected for path, expected in plan["inputs"].items()), "Inputs changed")
    rows = {row["case"]: row for row in load(PREVIOUS / "summary.json")["cases"]}
    real, controls = [], []
    for job in plan["jobs"]:
        case = job["case"]
        historical, proposed = (run(case, rows[case], arm) for arm in ("historical", "proposed"))
        require(historical["accepted"] == job["historic_accept"], "Historical stopping decision changed")
        real.append({"historical": historical, "proposed": proposed})
        if proposed["accepted"] and not historical["accepted"]:
            require(proposed["charged_tools"] > 0, "Rescue was unrelated to supplemental evidence")
            controls.extend(run(case, rows[case], variant) for variant in plan["controls"])
    require(len(controls) == len(CONTROLS), "Expected one matching recovery for controls")
    require(all(not row["accepted"] for row in controls), "Control accepted an unsupported single cause")
    require([row["charged_tools"] for row in controls] == [1, 1, 0], "Unexpected actions after control result")
    save(OUT / "summary.json", {"pairs": real, "controls": controls, "new_model_calls": 0,
                               "new_tools": sum(pair["proposed"]["actual_snapshot_tools"] for pair in real)})
    for pair in real:
        row = pair["proposed"]
        print(row["case"], pair["historical"]["event"]["decision"], row["event"]["decision"], row["charged_tools"])
    for row in controls:
        print(row["variant"], row["event"]["decision"], row["charged_tools"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("phase", choices=("prepare", "verify"))
    (prepare if cli.parse_args().phase == "prepare" else verify)()
