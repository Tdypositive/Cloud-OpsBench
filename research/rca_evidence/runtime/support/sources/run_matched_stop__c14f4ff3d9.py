"""Compare stopping policies using one native diagnostic prefix per frozen case."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from itertools import combinations
import json
from pathlib import Path
import sys
from types import SimpleNamespace


HERE = Path(__file__).resolve().parent
STUDY = HERE.parents[1]
BASE = STUDY / "CDEA嵌入Agent"
OUT = HERE / "results"
CASE_SEED = "new-scheduling-matched-stop-20261205-v1"
TIE_SEED = CASE_SEED + ":citations"
sys.path[:0] = [str(BASE), str(STUDY)]

import run_pairs
from budget_model import BudgetModel
from run_full_agent_batch import previous_project_cases, snapshot_files, source_fingerprints
from run_ledger_pilot import MAX_OUTPUT_TOKENS, MODEL, TEMPERATURE
from run_pairs import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, Snapshot, client, load, require, save, sha
from structured_review_model import structured_review_view


SETTINGS = {"model": MODEL, "temperature": TEMPERATURE, "max_output_tokens": MAX_OUTPUT_TOKENS,
            "thinking": False, "auto_retries": 0, "tool_limit": DEFAULT_TOOL_LIMIT,
            "native_model_limit": DEFAULT_MODEL_LIMIT - 1, "review_calls": 1}


def fingerprints(source):
    history_path = BASE / "results/scope-gate-replay/plan.json"
    historic = load(history_path)["files"]
    for name, expected in historic.items():
        require(sha(Path(name).read_bytes()) == expected, f"Historical verifier input changed: {name}")
    paths = [Path(__file__), HERE / "预实验协议.md", history_path, STUDY / "run_pilot.py"]
    paths.extend(BASE / name for name in ("scope_gate.py", "numbered_review.py", "claim_review.py",
                                          "structured_review_model.py", "run_full_agent_batch.py"))
    paths.extend((source / "agents/cloudops_skill_agent").rglob("*.py"))
    return source_fingerprints(source) | historic | {str(path): sha(path.read_bytes()) for path in paths}


def bucket(case):
    return OUT / case.replace("/", "_")


def prepare(source):
    excluded = previous_project_cases()
    pool = []
    for folder in (source / "benchmark/boutique/scheduling").iterdir():
        case = f"boutique/scheduling/{folder.name}"
        if (folder.name.isdecimal() and case not in excluded and (folder / "code").is_dir()
                and all((folder / name).is_file() for name in ("metadata.json", "tool_cache.json", "raw_data/logs.json"))):
            pool.append(case)
    order = sorted(pool, key=lambda case: sha(f"{CASE_SEED}:{case}".encode()))
    require(len(order) >= 4, "Fewer than four unused complete snapshots")
    jobs = [{"case": case} for case in order[:4]]
    files = fingerprints(source)
    snapshots = snapshot_files(source, jobs)
    for job in jobs:
        Snapshot(source, job["case"])
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"source": str(source), "case_seed": CASE_SEED, "tie_seed": TIE_SEED,
                             "jobs": jobs, "eligible": order, "project_exclusions": sorted(excluded),
                             "settings": SETTINGS, "files": files, "snapshots": snapshots})
    print(json.dumps({"frozen": jobs, "eligible": len(order), "snapshot_files": len(snapshots)}), flush=True)


def checked_plan(source):
    plan = load(OUT / "plan.json")
    require(plan["source"] == str(source) and plan["settings"] == SETTINGS, "Frozen settings changed")
    require(plan["files"] == fingerprints(source), "Frozen implementation changed")
    require(plan["snapshots"] == snapshot_files(source, plan["jobs"]), "Frozen snapshots changed")
    return plan


def journal(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def shared_review(source, case, path, predictions):
    from evidence_ledger import EvidenceLedger
    from numbered_review import ReviewPacket
    from scope_gate import assess_scope
    from tools.cloudops import render_tools_description

    trace = load(path / "trace.json")
    submit = next(step for step in trace["steps"] if step["action_type"] == "submit" and not step["error"])
    ledger = EvidenceLedger(trace["metadata"]["namespace"])
    for step in trace["steps"]:
        if step["step_id"] >= submit["step_id"]:
            break
        if step["action_type"] == "tool":
            ledger.append(SimpleNamespace(**step))
    packet = ReviewPacket.from_draft(ledger, {"top_3_predictions": predictions})
    prompt = packet.prompt(trace["question"], render_tools_description(Snapshot(source, case).registry))
    model_log = path.parent / "review.jsonl"
    records = journal(model_log)
    if not records:
        state = SimpleNamespace(max_steps=1, finished=False, stop_reason=None)
        with client() as sdk:
            model = BudgetModel(sdk, state, model_log)
            structured_review_view(model).generate(prompt)
        records = model.records
    require(len(records) == 1 and records[0]["prompt_sha256"] == sha(prompt.encode()),
            "Structured review does not match the frozen prefix")
    record = records[0]
    review, error = None, "incomplete_response"
    if record["status"] == "received" and record.get("finish_reason") == "stop":
        review, error = packet.parse(record.get("text"))
    admitted = bool(review and review["verdict"] == "supported" and review["candidate_id"] == packet.lead)
    finding = asdict(assess_scope(ledger, packet.candidates[packet.lead])) if admitted else None
    return {"lead": packet.candidates[packet.lead], "review": review, "review_error": error,
            "review_api_status": record["status"], "review_finish_reason": record.get("finish_reason"),
            "shared_pool": admitted, "scope": finding,
            "scope_accepts": bool(finding and finding["status"] in {"supported", "uncovered"}),
            "distinct_steps": len({ref["step"] for ref in review["evidence"]}) if admitted else None,
            "first_submit_step": submit["step_id"], "ledger": ledger.entries}


def online(source):
    from runtime.skills import SymptomDagRegistry

    plan = checked_plan(source)
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")
    run_pairs.DEFAULT_MODEL_LIMIT = SETTINGS["native_model_limit"]

    def run(job):
        case = job["case"]
        folder = bucket(case)
        if (folder / "result.json").is_file():
            return
        path = folder / "native"
        native_file = path / "result.json"
        if native_file.is_file():
            native = load(native_file)
        else:
            require(not path.exists(), f"Incomplete diagnosis exists for {case}; preserve before resuming")
            native = run_pairs.dispatch(source, case, False, path, skills)
            save(native_file, native)
        record = {"case": case, "native": native, "shared_pool": False, "scope": None, "scope_accepts": False}
        if native["accepted"]:
            record.update(shared_review(source, case, path, native["predictions"]))
        native_records = journal(path / "model.jsonl")
        review_records = journal(folder / "review.jsonl")
        require(len(native_records) == native["model_calls"] and len(review_records) == int(native["accepted"])
                and len(native_records) + len(review_records) <= DEFAULT_MODEL_LIMIT
                and native["tool_calls"] <= DEFAULT_TOOL_LIMIT, "Recorded budget exceeded")
        paths = (path / "trace.json", path / "model.jsonl", native_file, folder / "review.jsonl")
        record.update(model_calls=len(native_records) + len(review_records),
                      model_statuses=[row["status"] for row in native_records + review_records],
                      artifact_hashes={str(p): sha(p.read_bytes()) for p in paths if p.is_file()})
        save(folder / "result.json", record)
        print(json.dumps({key: record.get(key) for key in ("case", "shared_pool", "scope_accepts", "review_error",
                                                          "model_calls", "model_statuses")}), flush=True)

    first, *remaining = plan["jobs"]
    run(first)
    probe = load(bucket(first["case"]) / "result.json")
    require("received" in probe["model_statuses"], "First case could not reach the model; remaining cases untouched")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, remaining))


def score(source):
    from evaluation import prediction_scores

    plan = checked_plan(source)
    rows = [load(bucket(job["case"]) / "result.json") for job in plan["jobs"]]
    for row, job in zip(rows, plan["jobs"], strict=True):
        require(row["case"] == job["case"] and all(sha(Path(path).read_bytes()) == digest
                for path, digest in row["artifact_hashes"].items()), "Artifacts no longer match the run")
    for row in rows:
        truth = load(source / "benchmark" / row["case"] / "metadata.json")["result"]
        row.update(label=truth, native_scores=prediction_scores(row["native"]["predictions"], truth))
    pool = [row for row in rows if row["shared_pool"]]
    scope = [row for row in pool if row["scope_accepts"]]
    quota = len(scope)
    ranking = sorted(pool, key=lambda row: (-row["distinct_steps"], sha(f"{TIE_SEED}:{row['case']}".encode())))
    baseline = ranking[:quota]
    cutoff = baseline[-1]["distinct_steps"] if baseline else None
    fixed = [row for row in pool if cutoff is not None and row["distinct_steps"] > cutoff]
    tied = [row for row in pool if row["distinct_steps"] == cutoff]

    def evaluate(group):
        correct = sum(bool(row["native_scores"]["JRA"]) for row in group)
        return {"submitted": len(group), "correct": correct, "wrong": len(group) - correct,
                "coverage": len(group) / len(rows), "official_jra": correct / len(rows),
                "conditional_wrong": (len(group) - correct) / len(group) if group else None,
                "cases": [row["case"] for row in group]}

    all_ties = [evaluate(fixed + list(allocation)) for allocation in combinations(tied, quota - len(fixed))]
    result = {"cases": rows, "pool_size": len(pool), "native": evaluate([r for r in rows if r["native"]["accepted"]]),
              "scope": evaluate(scope), "citations": evaluate(baseline), "citation_ties": all_ties,
              "cutoff": cutoff, "uncovered": sum(row["scope"]["status"] == "uncovered" for row in pool),
              "tool_calls": sum(row["native"]["tool_calls"] for row in rows),
              "model_calls": sum(row["model_calls"] for row in rows)}
    save(OUT / "summary.json", result)
    print(json.dumps({key: value for key, value in result.items() if key != "cases"}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    parser.add_argument("--source", type=Path, default=Path("D:/RCA/data/Cloud-OpsBench"))
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    {"prepare": prepare, "online": online, "score": score}[args.phase](source)
