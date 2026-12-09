"""Freeze new cases and compare one shared numbered review with versus without node follow-up."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields
from itertools import combinations
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
STUDY = HERE.parents[1]
SOURCE = Path("D:/RCA/data/Cloud-OpsBench")
BASE = STUDY / "CDEA嵌入Agent"
PREP = HERE.parent / "调度算法接入预实验"
NATIVE = HERE.parent / "新案例同覆盖停止预实验"
OUT = HERE / "results"
SEED = "boutique-new-scheduling-followups-20261205-v1"
sys.path[:0] = [str(PREP), str(NATIVE), str(BASE), str(STUDY), str(SOURCE / "agents/cloudops_skill_agent")]

import run_pairs
from claim_integration import SnapshotTools
from evaluation import prediction_scores
from numbered_integration import NumberedReviewHooks
from run_full_agent_batch import snapshot_files
from run_new_batch import previous_cases
from run_matched_stop import SETTINGS, fingerprints, journal, shared_review
from run_pairs import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, Snapshot, load, require, save, sha
from runtime.core import CaseState, StepRecord, ToolExecutor
from runtime.skills import SymptomDagRegistry
from scheduling_followup import SchedulingFollowupHooks, scope_with_followups
from scoped_advisor import SCHEDULING_EVENT
from tools.cloudops import render_tools_description
from verify_followup import FrozenReview
from evidence_ledger import EvidenceLedger


def source_files():
    paths = (Path(__file__), HERE / "预实验协议.md", PREP / "scheduling_followup.py",
             PREP / "verify_followup.py", NATIVE / "run_matched_stop.py",
             STUDY / "CDEA统一选查/selection.py", BASE / "selector_joint_policy.py",
             BASE / "placement_readout.py", BASE / "claim_integration.py")
    return fingerprints(SOURCE) | {str(p): sha(p.read_bytes()) for p in paths}


def stratum(folder):
    reasons = []
    for key, raw in load(folder / "tool_cache.json").items():
        if not key.startswith("DescribeResource:") or not isinstance(raw, str):
            continue
        args = json.loads(key.partition(":")[2])
        if args.get("resource_type") not in ("pod", "pods", "po"):
            continue
        reasons.extend(match[2].casefold().split("preemption:", 1)[0] for match in SCHEDULING_EVENT.finditer(raw))
    if any("insufficient memory" in text for text in reasons):
        return "memory_event"
    if any("affinity/selector" in text and ("unschedulable" in text or "untolerated taint" in text) for text in reasons):
        return "mixed_constraints"
    return None


def previously_exposed():
    cases = previous_cases()
    pattern = re.compile(r"\bboutique(?:/|_|\\+)([a-z_]+?)(?:/|_|\\+)(\d+)\b")
    pool_fields = {"eligible", "eligible_cases", "eligible_by_stratum", "candidate_pool", "population"}
    for root in (STUDY, STUDY.parent / "cloudopsbench_path_audit"):
        for glob in ("*.py", "*.md", "*plan.json", "manifest.json"):
            for path in root.rglob(glob):
                if path.name == "CASE_PATHS.md" or HERE in path.parents:
                    continue
                if path.suffix == ".json":
                    obj = load(path)
                    text = json.dumps({k: v for k, v in obj.items() if k not in pool_fields}) if isinstance(obj, dict) else json.dumps(obj)
                else:
                    text = path.read_text(encoding="utf-8", errors="replace")
                cases.update(f"boutique/{group}/{number}" for group, number in pattern.findall(text))
    return cases


def prepare():
    excluded = previously_exposed()
    pools = {"memory_event": [], "mixed_constraints": []}
    for folder in (SOURCE / "benchmark/boutique/scheduling").iterdir():
        if not folder.name.isdecimal():
            continue
        key = "boutique/scheduling/" + folder.name
        if key in excluded or not all((folder / file).is_file() for file in ("metadata.json", "tool_cache.json", "raw_data/logs.json")):
            continue
        if group := stratum(folder):
            pools[group].append(key)
    jobs = []
    for group, candidates in pools.items():
        require(len(candidates) >= 2, f"Insufficient unseen cases for {group}")
        jobs.extend({"case": key, "stratum": group}
                    for key in sorted(candidates, key=lambda key: sha(f"{SEED}:{key}".encode()))[:2])
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"seed": SEED, "jobs": jobs, "eligible": {k: sorted(v) for k, v in pools.items()},
                             "excluded": sorted(excluded), "settings": SETTINGS, "files": source_files(),
                             "snapshots": snapshot_files(SOURCE, jobs)})
    print(json.dumps({"jobs": jobs, "pools": {k: len(v) for k, v in pools.items()}}), flush=True)


def checked_plan():
    plan = load(OUT / "plan.json")
    require(plan["files"] == source_files() and plan["settings"] == SETTINGS and plan["seed"] == SEED,
            "Frozen protocol, settings or code changed")
    require(plan["snapshots"] == snapshot_files(SOURCE, plan["jobs"]), "Frozen data changed")
    return plan


def arm(snapshot, trace, submit, prefix_tools, model_calls, log, enabled):
    ledger = EvidenceLedger(snapshot.namespace)
    for step in trace["steps"]:
        if step["step_id"] < submit["step_id"] and step["action_type"] == "tool":
            ledger.append(SimpleNamespace(**step))
    state = CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                      max_steps=DEFAULT_MODEL_LIMIT, current_step=submit["step_id"]-1)
    tools = SnapshotTools(ToolExecutor(snapshot.registry), state, ledger, snapshot.registry)
    tools.calls = prefix_tools
    review = FrozenReview(log)
    agent = SimpleNamespace(model=review, remaining=DEFAULT_MODEL_LIMIT - model_calls)
    args = (ledger, tools, agent, snapshot.registry, render_tools_description(snapshot.registry))
    if enabled:
        hooks = SchedulingFollowupHooks(*args, review_model=review)
    else:
        hooks = NumberedReviewHooks(*args, review_model=review, scope_assessor=scope_with_followups)
    # Online already verified the original JSON review. Present it once, without a new request or repair.
    hooks.repair_used = True
    original = {field.name: submit[field.name] for field in fields(StepRecord) if field.name in submit}
    result = hooks.after_action(state, StepRecord(**(original | {"prompt": ""})))
    event, = hooks.events
    require(len(review.records) == 1 and tools.calls <= DEFAULT_TOOL_LIMIT, "Review or tools exceeded budget")
    return {"accepted": result.action_type == "submit", "decision": event["decision"],
            "additional_queries": tools.calls - prefix_tools, "event": event}


def online():
    plan = checked_plan()
    skills = SymptomDagRegistry.load(SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    run_pairs.DEFAULT_MODEL_LIMIT = SETTINGS["native_model_limit"]

    def run(job):
        case = job["case"]
        folder = OUT / case.replace("/", "_")
        if (folder / "result.json").is_file():
            return load(folder / "result.json")
        native_path = folder / "native"
        result_path = native_path / "result.json"
        if result_path.is_file():
            native = load(result_path)
        else:
            native = run_pairs.dispatch(SOURCE, case, False, native_path, skills)
            save(result_path, native)
        review_log = folder / "review.jsonl"
        no_submission = {"accepted": False, "decision": "no_supported_review", "additional_queries": 0, "event": None}
        row = job | {"native": native, "review": None, "off": no_submission, "on": no_submission}
        if native["accepted"]:
            trace = load(native_path / "trace.json")
            submit = next(step for step in trace["steps"] if step["action_type"] == "submit" and not step["error"])
            review = shared_review(SOURCE, case, native_path, native["predictions"])
            row["review"] = review
            if review["shared_pool"]:
                snapshot = Snapshot(SOURCE, case)
                args = (snapshot, trace, submit, native["tool_calls"], native["model_calls"] + 1, review_log)
                row["off"], row["on"] = (arm(*args, enabled=enabled) for enabled in (False, True))
        native_calls = journal(native_path / "model.jsonl")
        review_calls = journal(review_log)
        row["model_calls"] = len(native_calls) + len(review_calls)
        require(row["model_calls"] <= DEFAULT_MODEL_LIMIT and len(review_calls) == int(native["accepted"]),
                "Unexpected model or review budget")
        require(row["off"]["additional_queries"] == 0, "Control acquired follow-up evidence")
        row["model_received"] = sum(record["status"] == "received" for record in native_calls + review_calls)
        paths = (native_path / "trace.json", native_path / "model.jsonl", result_path, review_log)
        row["artifacts"] = {str(path): sha(path.read_bytes()) for path in paths if path.is_file()}
        save(folder / "result.json", row)
        print(json.dumps({"case": case, "off": row["off"]["decision"], "on": row["on"]["decision"],
                          "tools": native["tool_calls"], "new_tools": row["on"]["additional_queries"],
                          "model_calls": row["model_calls"]}), flush=True)
        return row

    first, *others = plan["jobs"]
    require(run(first)["model_received"] > 0, "Model access failed on the first case")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, others))


def score():
    plan = checked_plan()
    cases = [load(OUT / job["case"].replace("/", "_") / "result.json") for job in plan["jobs"]]
    for row, job in zip(cases, plan["jobs"], strict=True):
        require(row["case"] == job["case"] and all(sha(Path(path).read_bytes()) == digest
                for path, digest in row["artifacts"].items()), "Archived response changed")
        truth = load(SOURCE / "benchmark" / row["case"] / "metadata.json")["result"]
        row.update(label=truth, correct=bool(prediction_scores(row["native"]["predictions"], truth)["JRA"]))

    def counts(rows):
        correct = sum(row["correct"] for row in rows)
        return {"submits": len(rows), "correct": correct, "wrong": len(rows)-correct,
                "correct_draft_withheld": sum(row["correct"] for row in cases)-correct}

    choices = {name: [row for row in cases if row[name]["accepted"]] for name in ("off", "on")}
    quota = min(map(len, choices.values()))
    matched = {}
    for name, rows in choices.items():
        ordered = sorted(rows, key=lambda row: sha(f"{SEED}:matched:{row['case']}".encode()))
        possibilities = [counts(group)["correct"] for group in combinations(ordered, quota)]
        matched[name] = counts(ordered[:quota]) | {"min_correct": min(possibilities), "max_correct": max(possibilities)}
    result = {"cases": cases, "summary": {name: counts(rows) for name, rows in choices.items()},
              "matched_quota": quota, "matched": matched,
              "additional_tool_queries": sum(row["on"]["additional_queries"] for row in cases),
              "prefix_tool_queries": sum(row["native"]["tool_calls"] for row in cases),
              "model_calls": sum(row["model_calls"] for row in cases)}
    save(OUT / "summary.json", result)
    print(json.dumps({k: v for k, v in result.items() if k != "cases"}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[parser.parse_args().phase]()
