"""Frozen paired pilot of the full ledger Agent versus native Skill Agent."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

from run_new_batch import STRATA, fingerprints, previous_cases, target
from run_pairs import dispatch as native_dispatch, failed_result, load, require, save, sha
from run_ledger_pilot import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, MAX_OUTPUT_TOKENS, MODEL, TEMPERATURE
from run_ledger_pilot import dispatch as full_dispatch, preflight
from run_paired_evaluation import summarize


HERE = Path(__file__).resolve().parent
OUT = HERE / "results/full-agent-new-cases"
ARMS = ("official", "full")
SEED = "shared-ledger-agent-new-public-reports-20261202"
IMPLEMENTATION = ("evidence_ledger.py", "ledger_review.py", "ledger_integration.py", "evidence_aware_advisor.py",
                  "scoped_advisor.py", "run_ledger_pilot.py")


def source_fingerprints(source):
    retained = load(HERE / "results/shared-ledger-pilot/plan.json")["files"]
    names = (*IMPLEMENTATION, "run_full_agent_batch.py", "完整Agent新案例协议.md")
    files = fingerprints(source) | {str(HERE / name): sha((HERE / name).read_bytes()) for name in names}
    for name in IMPLEMENTATION:
        path = str(HERE / name)
        require(files[path] == retained[path], f"Pilot implementation changed: {name}")
    local = HERE.parent
    for path in (source / "agents/cloudops_skill_agent/runtime/contracts.py",
                 source / "agents/cloudops_skill_agent/runtime/skills.py",
                 local / "v2.7通用证据改进/mechanism_evidence.py",
                 local / "真实LLM预实验/run_selection.py"):
        files[str(path)] = sha(path.read_bytes())
    return files


def previous_project_cases():
    cases = previous_cases()
    for folder in (HERE.parent, HERE.parent.parent / "cloudopsbench_path_audit"):
        for pattern in ("*.py", "*.md", "*plan.json", "manifest.json"):
            for path in folder.rglob(pattern):
                if path.name == "CASE_PATHS.md" or path == Path(__file__).resolve() or OUT in path.parents:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                seen = re.findall(r"\bboutique(?:/|_|\\+)([a-z_]+?)(?:/|_|\\+)(\d+)\b", text)
                cases.update(f"boutique/{group}/{number}" for group, number in seen)
    return cases


def snapshot_files(source, jobs):
    files = {}
    for job in jobs:
        case = source / "benchmark" / job["case"]
        inputs = [case / name for name in ("metadata.json", "tool_cache.json", "raw_data/logs.json")]
        inputs.extend(path for path in (case / "code").rglob("*") if path.is_file())
        files.update({str(path): sha(path.read_bytes()) for path in inputs if path.is_file()})
    return files


def prepare(source):
    excluded = previous_project_cases()
    candidates = {query: [] for query, _ in STRATA}
    for path in (source / "benchmark/boutique").glob("*/*/metadata.json"):
        key = f"boutique/{path.parents[1].name}/{path.parent.name}"
        if key in excluded or not path.with_name("tool_cache.json").is_file():
            continue
        report = load(path)["query"]
        if report in candidates:
            candidates[report].append(key)
    selected = {}
    for query, quota in STRATA:
        require(len(candidates[query]) >= quota, f"Not enough unseen cases for: {query}")
        ordered = sorted(candidates[query], key=lambda key: sha(f"{SEED}:{key}".encode()))
        selected.update(dict.fromkeys(ordered[:quota], query))
    order = sorted(selected, key=lambda key: sha(f"{SEED}:order:{key}".encode()))
    jobs = [{"case": key, "public_symptom": selected[key], "arms": ARMS if i % 2 == 0 else ARMS[::-1]}
            for i, key in enumerate(order)]
    code = source_fingerprints(source)
    snapshots = snapshot_files(source, jobs)
    checks = preflight()
    OUT.mkdir(exist_ok=False)
    save(OUT / "online_plan.json", {"source": str(source), "seed": SEED, "family": "Boutique",
              "settings": {"model": MODEL, "temperature": TEMPERATURE, "max_output_tokens": MAX_OUTPUT_TOKENS,
                           "tool_limit": DEFAULT_TOOL_LIMIT, "model_limit": DEFAULT_MODEL_LIMIT,
                           "thinking": False, "auto_retries": 0},
              "jobs": jobs, "excluded": sorted(excluded), "preflight": checks,
              "population_by_public_symptom": {query: len(pool) for query, pool in candidates.items()},
              "source_files": code, "snapshot_files": snapshots})
    print(json.dumps({"jobs": jobs, "excluded": len(excluded), "snapshot_files": len(snapshots)}), flush=True)


def checked_plan(source):
    plan = load(OUT / "online_plan.json")
    require(plan["source"] == str(source), "Frozen source changed")
    require(plan["source_files"] == source_fingerprints(source), "Frozen code changed")
    require(plan["snapshot_files"] == snapshot_files(source, plan["jobs"]), "Frozen snapshots changed")
    return plan


def dispatch(source, key, arm, skills):
    folder = target(OUT, key, arm)
    if (folder / "result.json").is_file():
        return
    try:
        require(not folder.exists(), "A previous dispatch lacks a final record")
        if arm == "official":
            result = native_dispatch(source, key, False, folder, skills)
        else:
            row = full_dispatch(source, key, "ledger_cdea_asrs", skills, folder)
            result = row | {"tool_calls": row["tools"], "model_calls": row["models"],
                            "accepted": row["status"] == "accept"}
    except Exception as exc:
        result = failed_result(key, arm, folder, type(exc).__name__)
    else:
        model = [json.loads(line) for line in (folder / "model.jsonl").read_text(encoding="utf-8").splitlines()]
        result.update(case=key, arm=arm, truncations=sum(row.get("finish_reason") == "length" for row in model),
                      known_tokens=sum((row.get("usage") or {}).get("total_tokens", 0) for row in model),
                      unknown_usage_requests=sum(row.get("usage") is None for row in model))
        save(folder / "result.json", result)
    print(json.dumps({k: result[k] for k in ("case", "arm", "status", "tool_calls", "model_calls")}), flush=True)


def online(source):
    from runtime.skills import SymptomDagRegistry

    plan = checked_plan(source)
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")

    def paired(job):
        for arm in job["arms"]:
            dispatch(source, job["case"], arm, skills)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(paired, plan["jobs"]))


def shadow(key, arm, row):
    from evidence_ledger import EvidenceLedger
    from ledger_review import review

    if not row["accepted"]:
        return None
    trace = load(target(OUT, key, arm) / "trace.json")
    ledger = EvidenceLedger(trace["metadata"]["namespace"])
    for step in trace["steps"]:
        if step["action_type"] == "submit" and not step["error"]:
            break
        if step["action_type"] == "tool":
            ledger.append(SimpleNamespace(**step))
    assessment = review(ledger, row["predictions"][0])
    return {"status": assessment.status, "references": assessment.refs, "reason": assessment.reason}


def score(source):
    from evaluation import prediction_scores

    plan = checked_plan(source)
    require(all((target(OUT, job["case"], arm) / "result.json").is_file()
                for job in plan["jobs"] for arm in ARMS), "Both arms must finish before scoring")
    pairs = []
    for job in plan["jobs"]:
        key = job["case"]
        truth = load(source / "benchmark" / key / "metadata.json")["result"]
        row = {"case": key, "public_symptom": job["public_symptom"], "label": truth}
        for arm in ARMS:
            result = load(target(OUT, key, arm) / "result.json")
            result["scores"] = prediction_scores(result["predictions"], truth)
            result["shadow_review"] = shadow(key, arm, result)
            result["first_draft_scores"] = prediction_scores(
                result["reviews"][0]["draft"]["top_3_predictions"], truth) if result.get("reviews") else None
            row[arm] = result
        pairs.append(row)
    paired_counts = Counter()
    shared = []
    for row in pairs:
        official, full = (bool(row[arm]["scores"]["JRA"]) for arm in ARMS)
        paired_counts[("both_correct" if full else "official_only") if official else ("full_only" if full else "neither")] += 1
        if official and full:
            shared.append(row)
    overall = {}
    for arm in ARMS:
        rows = [row[arm] for row in pairs]
        overall[arm] = summarize(rows) | {"truncations": sum(row.get("truncations", 0) for row in rows),
            "status_counts": dict(Counter(row["status"] for row in rows)),
            "shared_correct_tool_calls": sum(row[arm]["tool_calls"] for row in shared),
            "shadow_review": dict(Counter(row["shadow_review"]["status"] for row in rows if row["shadow_review"])),
            "review_events": dict(Counter(f"{event['decision']}/{event['status']}"
                                 for row in rows for event in row.get("reviews", [])))}
    save(OUT / "summary.json", {"overall": overall, "pair_counts": dict(paired_counts), "pairs": pairs})
    print(json.dumps({"overall": overall, "pair_counts": dict(paired_counts)}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    {"prepare": prepare, "online": online, "score": score}[args.phase](source)
