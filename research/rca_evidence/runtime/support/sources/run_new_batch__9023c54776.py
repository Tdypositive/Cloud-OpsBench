"""Evaluate the frozen native-Agent recommendation adapter on a new public-symptom batch."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "v2.6整批回归"))
from run_pairs import dispatch, DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, failed_result, load, require, save, sha
from run_batch import dependencies
from run_paired_evaluation import MODEL, TEMPERATURE, summarize

SEED = "frozen-agent-cdea-public-symptom-20261202"
STRATA = (
    ("Partial Service Unreachability.", 3),
    ("Service Availability Disruption.", 2),
    ("Service abnormal restart.", 2),
    ("Service Performance Degradation.", 1),
)
ARMS = ("native", "cdea")


def fingerprints(source):
    base = source / "agents/cloudops_skill_agent/harness"
    paths = [HERE / name for name in ("run_new_batch.py", "run_pairs.py", "advisor.py", "新批次协议.md")]
    paths += [ROOT / name for name in ("CDEA统一选查/selection.py", "CDEA证据缺口改进/cdea_control.py",
                                      "新案例配对验证/run_new_pairs.py", "v2.10通用预算/budget_model.py")]
    paths.extend(sorted((base / "skills/boutique").glob("*.yaml")))
    paths += [base / "context.py", base / "system_prompt.md"]
    return dependencies(source) | {str(p): sha(p.read_bytes()) for p in paths}


def previous_cases():
    used = {"boutique/service/50", "boutique/service/51", "boutique/admission/4",
            "boutique/admission/12", "boutique/admission/13", "boutique/scheduling/90"}
    for trace in ROOT.rglob("trace.json"):
        for parent in trace.parents:
            match = re.fullmatch(r"boutique_([a-z_]+)_(\d+)", parent.name)
            if match:
                used.add(f"boutique/{match[1]}/{match[2]}")
                break
    return used


def prepare(source, out):
    previous = load(HERE / "results/plan.json")
    advisor = str(HERE / "advisor.py")
    require(previous["files"][advisor] == sha(Path(advisor).read_bytes()), "Original recommendation rules changed")
    excluded = previous_cases()
    choices = {text: [] for text, _ in STRATA}
    for f in (source / "benchmark/boutique").glob("*/*/metadata.json"):
        key = f"boutique/{f.parents[1].name}/{f.parent.name}"
        if key in excluded:
            continue
        query = load(f)["query"]
        if query in choices:
            choices[query].append(key)
    selected = {}
    for text, n in STRATA:
        require(len(choices[text]) >= n, f"Not enough cases for {text}")
        selected.update({key: text for key in sorted(choices[text], key=lambda k: sha(f"{SEED}:{k}".encode()))[:n]})
    order = sorted(selected, key=lambda k: sha(f"{SEED}:order:{k}".encode()))
    jobs = [{"case": key, "public_symptom": selected[key],
             "arms": list(ARMS if i % 2 == 0 else reversed(ARMS))} for i, key in enumerate(order)]
    snapshots = [source / "benchmark" / key / name for key in order
                 for name in ("metadata.json", "tool_cache.json", "raw_data/logs.json")]
    save(out / "online_plan.json", {"source": str(source), "model": MODEL, "temperature": TEMPERATURE,
              "tool_limit": DEFAULT_TOOL_LIMIT, "model_limit": DEFAULT_MODEL_LIMIT, "seed": SEED, "jobs": jobs,
              "excluded": sorted(excluded), "population_by_public_symptom": {k: len(v) for k, v in choices.items()},
              "source_files": fingerprints(source),
              "snapshot_files": {str(p): sha(p.read_bytes()) for p in snapshots if p.is_file()}})
    print(json.dumps({"cases": order, "runs": len(jobs)*2}), flush=True)


def target(out, key, arm):
    return out / "runs" / key.replace("/", "_") / arm


def online(source, out):
    from runtime.skills import SymptomDagRegistry

    plan = load(out / "online_plan.json")
    require(plan["source"] == str(source) and plan["source_files"] == fingerprints(source), "Frozen code changed")
    require(all(sha(Path(f).read_bytes()) == digest for f, digest in plan["snapshot_files"].items()),
            "Frozen snapshot changed")
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")

    def run_pair(job):
        key = job["case"]
        for arm in job["arms"]:
            folder = target(out, key, arm)
            if (folder / "result.json").is_file():
                continue
            try:
                require(not folder.exists(), "Earlier dispatch already exists")
                row = dispatch(source, key, arm == "cdea", folder, skills)
            except Exception as exc:
                row = failed_result(key, arm, folder, type(exc).__name__)
            else:
                save(folder / "result.json", row | {"case": key, "arm": arm})
            print(json.dumps({"case": key, "arm": arm, "status": row["status"],
                              "tools": row["tool_calls"], "models": row["model_calls"]}), flush=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(run_pair, plan["jobs"]))


def score(source, out):
    from evaluation import prediction_scores

    plan = load(out / "online_plan.json")
    results, pairs = [], []
    for job in plan["jobs"]:
        key = job["case"]
        paths = {arm: target(out, key, arm) / "result.json" for arm in ARMS}
        require(all(path.is_file() for path in paths.values()), "A paired arm is missing")
        file = source / "benchmark" / key / "metadata.json"
        require(sha(file.read_bytes()) == plan["snapshot_files"][str(file)], "Metadata changed")
        label = load(file)["result"]
        row = {"case": key, "public_symptom": job["public_symptom"], "label": label}
        for arm, path in paths.items():
            data = load(path)
            data["scores"] = prediction_scores(data["predictions"], label)
            results.append(data)
            row[arm] = data
        pairs.append(row)
    overall = {arm: summarize([row for row in results if row["arm"] == arm]) for arm in ARMS}
    counts = {"both_correct": sum(bool(p["native"]["scores"]["JRA"] and p["cdea"]["scores"]["JRA"]) for p in pairs),
              "native_only": sum(bool(p["native"]["scores"]["JRA"] and not p["cdea"]["scores"]["JRA"]) for p in pairs),
              "cdea_only": sum(bool(p["cdea"]["scores"]["JRA"] and not p["native"]["scores"]["JRA"]) for p in pairs),
              "neither": sum(not (p["native"]["scores"]["JRA"] or p["cdea"]["scores"]["JRA"]) for p in pairs)}
    save(out / "summary.json", {"overall": overall, "pair_counts": counts, "pairs": pairs})
    print(json.dumps({"overall": overall, "pair_counts": counts}, ensure_ascii=False))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("phase", choices=("prepare", "online", "score"))
    cli.add_argument("--source", required=True, type=Path)
    args = cli.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    out = HERE / "results/new-public-batch"
    out.mkdir(parents=True, exist_ok=True)
    {"prepare": prepare, "online": online, "score": score}[args.phase](source, out)


if __name__ == "__main__":
    main()
