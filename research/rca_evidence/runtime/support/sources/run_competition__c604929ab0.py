"""Probe competition and automatic continuation on preregistered, unused scheduling cases."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields
from itertools import combinations
import json
from pathlib import Path
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "新案例调度补查对照"
EXTENSION = HERE.parent / "调度前置取证预实验"
OUT = HERE / "results"
SEED = "boutique-competing-scheduling-20261205-v1"
QUOTAS = {"taint_mixed": 3, "selector_cordon": 2, "memory": 1}
sys.path[:0] = [str(PREVIOUS), str(EXTENSION)]

import run_new_followup as common
from inventory_followup import InventoryFollowupHooks
from run_pairs import load, require, save, sha


def code_files():
    paths = (Path(__file__), HERE / "预实验协议.md", EXTENSION / "inventory_followup.py",
             PREVIOUS / "run_new_followup.py", EXTENSION / "results/plan.json")
    return common.source_files() | {str(p): sha(p.read_bytes()) for p in paths}


def group(folder):
    reasons = []
    for key, raw in load(folder / "tool_cache.json").items():
        if not key.startswith("DescribeResource:") or not isinstance(raw, str):
            continue
        if json.loads(key.partition(":")[2]).get("resource_type") not in ("pods", "pod", "po"):
            continue
        reasons.extend(match[2].casefold().split("preemption:", 1)[0] for match in common.SCHEDULING_EVENT.finditer(raw))
    if any("untolerated taint" in text and ("affinity/selector" in text or "were unschedulable" in text) for text in reasons):
        return "taint_mixed"
    if any("affinity/selector" in text and "were unschedulable" in text for text in reasons):
        return "selector_cordon"
    if any("insufficient memory" in text for text in reasons):
        return "memory"
    return None


def prepare():
    excluded = common.previously_exposed()
    pools = {key: [] for key in QUOTAS}
    for folder in (common.SOURCE / "benchmark/boutique/scheduling").iterdir():
        case = "boutique/scheduling/" + folder.name
        if (not folder.name.isdecimal() or case in excluded
                or not all((folder / name).is_file() for name in ("tool_cache.json", "metadata.json", "raw_data/logs.json"))):
            continue
        if stratum := group(folder):
            pools[stratum].append(case)
    jobs = []
    for stratum, count in QUOTAS.items():
        pool = pools[stratum]
        require(len(pool) >= count, f"Insufficient unused cases for {stratum}")
        jobs.extend({"case": case, "stratum": stratum}
                    for case in sorted(pool, key=lambda case: sha(f"{SEED}:{case}".encode()))[:count])
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"jobs": jobs, "seed": SEED, "settings": common.SETTINGS, "excluded": sorted(excluded),
                             "eligible": pools, "files": code_files(),
                             "snapshots": common.snapshot_files(common.SOURCE, jobs)})
    print(json.dumps({"jobs": jobs, "pool_sizes": {k: len(v) for k, v in pools.items()}}), flush=True)


def checked_plan():
    plan = load(OUT / "plan.json")
    require(plan["seed"] == SEED and plan["settings"] == common.SETTINGS and plan["files"] == code_files(),
            "Frozen experiment inputs changed")
    require(plan["snapshots"] == common.snapshot_files(common.SOURCE, plan["jobs"]), "Frozen dataset changed")
    return plan


def with_inventory(snapshot, trace, submit, native, log):
    ledger = common.EvidenceLedger(snapshot.namespace)
    for step in trace["steps"]:
        if step["step_id"] < submit["step_id"] and step["action_type"] == "tool":
            ledger.append(SimpleNamespace(**step))
    state = common.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                            max_steps=common.DEFAULT_MODEL_LIMIT, current_step=submit["step_id"] - 1)
    backend = common.ToolExecutor(snapshot.registry)
    tools = common.SnapshotTools(backend, state, ledger, snapshot.registry)
    tools.calls = native["tool_calls"]
    review = common.FrozenReview(log)
    agent = SimpleNamespace(model=review, remaining=common.DEFAULT_MODEL_LIMIT - native["model_calls"] - 1)
    hooks = InventoryFollowupHooks(ledger, tools, agent, snapshot.registry, common.render_tools_description(snapshot.registry),
                                   review_model=review)
    hooks.repair_used = True
    original = {field.name: submit[field.name] for field in fields(common.StepRecord) if field.name in submit}
    result = hooks.after_action(state, common.StepRecord(**(original | {"prompt": ""})))
    event, = hooks.events
    require(len(review.records) == 1 and tools.calls <= common.DEFAULT_TOOL_LIMIT, "Exceeded common budget")
    return {"accepted": result.action_type == "submit", "decision": event["decision"],
            "additional_queries": tools.calls - native["tool_calls"], "event": event}


def online():
    plan = checked_plan()
    skills = common.SymptomDagRegistry.load(common.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    common.run_pairs.DEFAULT_MODEL_LIMIT = common.SETTINGS["native_model_limit"]

    def case_run(job):
        case = job["case"]
        folder = OUT / case.replace("/", "_")
        if (folder / "result.json").is_file():
            return load(folder / "result.json")
        path = folder / "native"
        native_result = path / "result.json"
        if native_result.is_file():
            native = load(native_result)
        else:
            native = common.run_pairs.dispatch(common.SOURCE, case, False, path, skills)
            save(native_result, native)
        empty = {"accepted": False, "decision": "no_supported_review", "additional_queries": 0, "event": None}
        row = job | {"native": native, "review": None, "off": empty, "on": empty}
        log = folder / "review.jsonl"
        if native["accepted"]:
            trace = load(path / "trace.json")
            submit = next(step for step in trace["steps"] if step["action_type"] == "submit" and not step["error"])
            review = common.shared_review(common.SOURCE, case, path, native["predictions"])
            row["review"] = review
            if review["shared_pool"]:
                snap = common.Snapshot(common.SOURCE, case)
                row["off"] = common.arm(snap, trace, submit, native["tool_calls"], native["model_calls"] + 1, log, False)
                row["on"] = with_inventory(snap, trace, submit, native, log)
        native_records = common.journal(path / "model.jsonl")
        reviews = common.journal(log)
        row["model_calls"] = len(native_records) + len(reviews)
        row["model_received"] = sum(x["status"] == "received" for x in native_records + reviews)
        require(row["model_calls"] <= common.DEFAULT_MODEL_LIMIT and len(reviews) == int(native["accepted"]),
                "Common review or model budget mismatch")
        paths = (path / "trace.json", path / "model.jsonl", native_result, log)
        row["artifact_hashes"] = {str(p): sha(p.read_bytes()) for p in paths if p.is_file()}
        save(folder / "result.json", row)
        print(json.dumps({"case": case, "off": row["off"]["decision"], "on": row["on"]["decision"],
                          "prefix_queries": native["tool_calls"], "followups": row["on"]["additional_queries"],
                          "model_calls": row["model_calls"]}), flush=True)
        return row

    first, *remaining = plan["jobs"]
    require(case_run(first)["model_received"] > 0, "First case could not reach the model")
    with ThreadPoolExecutor(max_workers=3) as executor:
        list(executor.map(case_run, remaining))


def score():
    plan = checked_plan()
    rows = [load(OUT / job["case"].replace("/", "_") / "result.json") for job in plan["jobs"]]
    for row, job in zip(rows, plan["jobs"], strict=True):
        require(row["case"] == job["case"] and all(sha(Path(p).read_bytes()) == value
                for p, value in row["artifact_hashes"].items()), "Changed result provenance")
        truth = load(common.SOURCE / "benchmark" / row["case"] / "metadata.json")["result"]
        row.update(label=truth, correct=bool(common.prediction_scores(row["native"]["predictions"], truth)["JRA"]))

    def tally(candidates):
        correct = sum(row["correct"] for row in candidates)
        return {"submitted": len(candidates), "correct": correct, "wrong": len(candidates) - correct,
                "correct_draft_withheld": sum(row["correct"] for row in rows) - correct}

    original = [r for r in rows if r["native"]["accepted"]]
    reviewed = [r for r in rows if (r["review"] or {}).get("shared_pool")]
    off = [r for r in rows if r["off"]["accepted"]]
    on = [r for r in rows if r["on"]["accepted"]]
    statuses = [r["on"]["event"]["scope_finding"]["status"] for r in reviewed
                if r["on"]["event"] and r["on"]["event"].get("scope_finding")]
    k = len(on)
    require(k <= len(reviewed), "On submitted beyond the reviewed pool")
    ranked = sorted(reviewed, key=lambda r: (-r["review"]["distinct_steps"], sha(f"{SEED}:tie:{r['case']}".encode())))
    boundary = ranked[k-1]["review"]["distinct_steps"] if k else None
    forced = [r for r in ranked if k and r["review"]["distinct_steps"] > boundary]
    tied = [r for r in ranked if r["review"]["distinct_steps"] == boundary]
    alternatives = [tally(forced + list(option))["correct"] for option in combinations(tied, k - len(forced))]
    report = {"cases": rows, "native": tally(original), "review_only": tally(reviewed), "off": tally(off), "on": tally(on),
              "matched_quota": k, "matched_citation_counts": tally(ranked[:k]),
              "matched_correct_range": [min(alternatives), max(alternatives)], "matched_allocations": len(alternatives),
              "scope_status_counts": {status: statuses.count(status) for status in sorted(set(statuses))},
              "prefix_tools": sum(r["native"]["tool_calls"] for r in rows),
              "followup_tools": sum(r["on"]["additional_queries"] for r in rows),
              "model_calls": sum(r["model_calls"] for r in rows)}
    save(OUT / "summary.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "cases"}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[parser.parse_args().phase]()
