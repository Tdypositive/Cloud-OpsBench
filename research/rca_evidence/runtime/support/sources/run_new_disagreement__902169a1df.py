"""Validate the disagreement branch on frozen new selector snapshots."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields
import json
from pathlib import Path
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
TRIAL = HERE.parent / "调度竞争案例预实验"
VARIANT = HERE.parent / "复核分歧双候选预实验"
OUT = HERE / "results"
SEED = "new-selector-disagreement-20261205-v1"
GROUPS = ("matching_cordoned", "no_match")
sys.path[:0] = [str(TRIAL), str(VARIANT)]

import run_competition as prior
from disagreement_followup import DisagreementFollowupHooks
from inventory_followup import InventoryFollowupHooks
from run_pairs import load, require, save, sha
from run_symmetric_new_cases import classify
from runtime.core import OutputParser

common = prior.common


def files():
    paths = (Path(__file__), HERE / "预实验协议.md", VARIANT / "disagreement_followup.py",
             VARIANT / "results/plan.json", common.BASE / "symmetric_placement_review.py",
             common.BASE / "run_symmetric_new_cases.py", common.STUDY / "v2.7通用证据改进/mechanism_evidence.py")
    return prior.code_files() | {str(p): sha(p.read_bytes()) for p in paths}


def prepare():
    excluded = common.previously_exposed()
    eligible = {key: [] for key in GROUPS}
    for folder in (common.SOURCE / "benchmark/boutique/scheduling").iterdir():
        case = f"boutique/scheduling/{folder.name}"
        if (case in excluded or not folder.name.isdecimal()
                or not all((folder / p).is_file() for p in ("metadata.json", "tool_cache.json", "raw_data/logs.json"))):
            continue
        if (group := classify(folder)) in eligible:
            eligible[group].append(case)
    jobs = []
    for group, candidates in eligible.items():
        require(len(candidates) >= 2, f"Not enough unseen observations for {group}")
        jobs.extend({"case": case, "group": group}
                    for case in sorted(candidates, key=lambda x: sha(f"{SEED}:{x}".encode()))[:2])
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"cases": jobs, "settings": common.SETTINGS, "files": files(), "seed": SEED,
                             "snapshots": common.snapshot_files(common.SOURCE, jobs),
                             "eligible": eligible, "excluded": sorted(excluded)})
    print(json.dumps({"jobs": jobs, "eligible": {key: len(v) for key, v in eligible.items()}}), flush=True)


def checked_plan():
    plan = load(OUT / "plan.json")
    require(plan["files"] == files() and plan["settings"] == common.SETTINGS and plan["seed"] == SEED, "Code or settings changed")
    require(plan["snapshots"] == common.snapshot_files(common.SOURCE, plan["cases"]), "Snapshots changed")
    return plan


def compare(case, native, folder):
    trace = load(folder / "native/trace.json")
    submit = next(step for step in trace["steps"] if step["action_type"] == "submit" and not step["error"])
    draft = submit["action_input"]
    require(OutputParser().validate_submit_payload(draft) is None, "Original draft is invalid")
    snap = common.Snapshot(common.SOURCE, case)
    description = common.render_tools_description(snap.registry)
    backend = common.ToolExecutor(snap.registry)
    cache = {}

    def evaluate(enabled):
        ledger = common.EvidenceLedger(snap.namespace)
        for step in trace["steps"]:
            if step["step_id"] < submit["step_id"] and step["action_type"] == "tool":
                ledger.append(SimpleNamespace(**step))
        state = common.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                                 max_steps=common.DEFAULT_MODEL_LIMIT, current_step=submit["step_id"]-1)

        def execute(tool, arguments):
            key = tool, tuple(sorted(arguments.items()))
            if not enabled:
                require(key not in cache, "Unexpected repeated supplemental query")
                cache[key] = backend.execute(tool, arguments)
            require(key in cache, "The disagreement arm unexpectedly needs a new tool response")
            return cache[key]

        tools = common.SnapshotTools(SimpleNamespace(execute=execute), state, ledger, snap.registry)
        tools.calls = native["tool_calls"]
        review = common.FrozenReview(folder / "review.jsonl")
        model = SimpleNamespace(model=review, remaining=common.DEFAULT_MODEL_LIMIT - native["model_calls"] - 1)
        cls = DisagreementFollowupHooks if enabled else InventoryFollowupHooks
        hooks = cls(ledger, tools, model, snap.registry, description, review_model=review)
        hooks.repair_used = True
        original = {field.name: submit[field.name] for field in fields(common.StepRecord) if field.name in submit}
        returned = hooks.after_action(state, common.StepRecord(**(original | {"prompt": "", "final_answer": json.dumps(draft, ensure_ascii=False)})))
        event, = hooks.events
        accepted = returned.action_type == "submit"
        if accepted:
            require(json.loads(returned.final_answer) == draft, "Audit changed the candidate list")
        require(len(review.records) == 1 and tools.calls <= common.DEFAULT_TOOL_LIMIT, "Budget exceeded")
        return {"accepted": accepted, "decision": event["decision"], "event": event,
                "supplemental_queries": tools.calls - native["tool_calls"]}

    off, on = (evaluate(enabled) for enabled in (False, True))
    require(off["supplemental_queries"] == on["supplemental_queries"] == len(cache), "Different supplemental paths")
    return off, on


def online():
    plan = checked_plan()
    skills = common.SymptomDagRegistry.load(common.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    common.run_pairs.DEFAULT_MODEL_LIMIT = common.SETTINGS["native_model_limit"]

    def run(job):
        case = job["case"]
        folder = OUT / case.replace("/", "_")
        result_path = folder / "result.json"
        if result_path.is_file():
            return load(result_path)
        native_path = folder / "native"
        native_record = native_path / "result.json"
        if native_record.is_file():
            native = load(native_record)
        else:
            native = common.run_pairs.dispatch(common.SOURCE, case, False, native_path, skills)
            save(native_record, native)
        blank = {"accepted": False, "decision": "no_draft", "event": None, "supplemental_queries": 0}
        record = job | {"native": native, "off": blank, "on": blank, "review": None}
        if native["accepted"]:
            record["review"] = common.shared_review(common.SOURCE, case, native_path, native["predictions"])
            record["off"], record["on"] = compare(case, native, folder)
        native_log = native_path / "model.jsonl"
        review_log = folder / "review.jsonl"
        calls = common.journal(native_log) + common.journal(review_log)
        require(len(calls) == native["model_calls"] + int(native["accepted"]) <= common.DEFAULT_MODEL_LIMIT,
                "Unexpected number of actual model requests")
        record["model_calls"] = len(calls)
        record["model_received"] = sum(x["status"] == "received" for x in calls)
        record["hashes"] = {str(path): sha(path.read_bytes()) for path in
                             (native_log, review_log, native_path / "trace.json", native_record) if path.is_file()}
        save(result_path, record)
        print(json.dumps({"case": case, "root": (record["review"] or {}).get("lead", {}).get("root_cause"),
                          "off": record["off"]["decision"], "on": record["on"]["decision"],
                          "model_calls": len(calls)}), flush=True)
        return record

    first, *remaining = plan["cases"]
    require(run(first)["model_received"] > 0, "First case could not reach the model")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, remaining))


def score():
    plan = checked_plan()
    results = [load(OUT / job["case"].replace("/", "_") / "result.json") for job in plan["cases"]]
    for row, job in zip(results, plan["cases"], strict=True):
        require(row["case"] == job["case"] and all(sha(Path(path).read_bytes()) == digest for path, digest in row["hashes"].items()),
                "Archived case inputs changed")
        label = load(common.SOURCE / "benchmark" / row["case"] / "metadata.json")["result"]
        row.update(label=label, correct=bool(common.prediction_scores(row["native"]["predictions"], label)["JRA"]))

    def counts(arm):
        accepted = [row for row in results if row[arm]["accepted"]]
        correct = sum(row["correct"] for row in accepted)
        return {"submissions": len(accepted), "correct": correct, "wrong": len(accepted)-correct,
                "correct_withheld": sum(row["correct"] for row in results)-correct}

    changed = [r for r in results if r["off"]["accepted"] != r["on"]["accepted"]]
    summary = {arm: counts(arm) for arm in ("native", "off", "on")}
    summary.update(changed=[r["case"] for r in changed],
                   reviewer_alternates=sum(bool((r["on"]["event"] or {}).get("alternate_supported")) for r in results),
                   symmetric_checks=sum("candidate_scope_audit" in (r["on"]["event"] or {}) for r in results),
                   prefix_tools=sum(r["native"]["tool_calls"] for r in results),
                   additional_tools=sum(r["off"]["supplemental_queries"] for r in results),
                   model_calls=sum(r["model_calls"] for r in results))
    save(OUT / "summary.json", {"cases": results, "summary": summary})
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[parser.parse_args().phase]()
