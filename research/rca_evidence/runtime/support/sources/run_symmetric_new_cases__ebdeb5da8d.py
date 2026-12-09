"""Compare symmetric and original review on new, evidence-enriched scheduling cases."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from run_full_agent_batch import previous_project_cases, snapshot_files, source_fingerprints, target
from run_ledger_pilot import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, MAX_OUTPUT_TOKENS, MODEL, TEMPERATURE
from run_pairs import failed_result, load, require, save, sha
from run_selector_joint_agent import dispatch


HERE = Path(__file__).resolve().parent
OUT = HERE / "results/symmetric-scheduling-new-cases"
SEED = "symmetric-placement-holdout-20261202"
QUOTAS = {"matching_cordoned": 4, "no_match": 2}
ARMS = ("original", "symmetric")


def classify(case_dir):
    from evidence_ledger import described_pod
    from mechanism_evidence import cluster_snapshot
    from run_pilot import label_map
    from scope_gate import UNSCHEDULABLE, displayed_values

    cache = load(case_dir / "tool_cache.json")
    raw = cache.get("GetClusterConfiguration:{}") or cache.get("GetClusterConfiguration")
    cluster = cluster_snapshot(json.dumps(raw)) if isinstance(raw, dict) else cluster_snapshot(raw) if isinstance(raw, str) else None
    if not cluster or not cluster["nodes"]:
        return None
    buckets = []
    for key, value in cache.items():
        if not key.startswith("DescribeResource:") or not isinstance(value, str):
            continue
        args = json.loads(key.split(":", 1)[1])
        if args.get("resource_type") not in ("pod", "pods"):
            continue
        pod = described_pod(value)
        fields = displayed_values(value, "Node-Selectors")
        rule = label_map(",".join(fields)) if fields else None
        if pod["status"] != "Pending" or not rule or not pod["scheduler_events"]:
            continue
        event = pod["scheduler_events"][-1]
        reason = " ".join(event["restrictions"]).casefold()
        if event["nodes"] != cluster["count"] or "affinity/selector" not in reason or "were unschedulable" not in reason:
            continue
        matches = [node for node in cluster["nodes"] if all(node["labels"].get(k) == v for k, v in rule.items())]
        if not matches:
            buckets.append("no_match")
        elif all(f"{UNSCHEDULABLE}:NoSchedule" in node["taints"] for node in matches):
            buckets.append("matching_cordoned")
    return buckets[0] if len(buckets) == 1 else None


def inputs(source):
    names = ("run_symmetric_new_cases.py", "对称核验新案例协议.md", "run_selector_joint_agent.py", "symmetric_placement_review.py",
             "selector_joint_policy.py", "numbered_integration.py", "numbered_review.py", "claim_integration.py", "claim_review.py",
             "structured_review_model.py", "placement_readout.py", "scope_gate.py")
    return source_fingerprints(source) | {str(HERE / name): sha((HERE / name).read_bytes()) for name in names}


def prepare(source):
    excluded = previous_project_cases()
    pool = {key: [] for key in QUOTAS}
    for meta in (source / "benchmark/boutique/scheduling").glob("*/metadata.json"):
        case = f"boutique/scheduling/{meta.parent.name}"
        if case in excluded or not meta.with_name("tool_cache.json").is_file():
            continue
        if stratum := classify(meta.parent):
            pool[stratum].append(case)
    selected = {}
    for bucket, count in QUOTAS.items():
        require(len(pool[bucket]) >= count, f"Only {len(pool[bucket])} eligible unused cases in {bucket}")
        ordered = sorted(pool[bucket], key=lambda case: sha(f"{SEED}:{case}".encode()))
        selected.update(dict.fromkeys(ordered[:count], bucket))
    cases = sorted(selected, key=lambda case: sha(f"{SEED}:order:{case}".encode()))
    jobs = [{"case": case, "stratum": selected[case], "arms": ARMS if i % 2 == 0 else ARMS[::-1]}
            for i, case in enumerate(cases)]
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"jobs": jobs, "population": {k: len(v) for k, v in pool.items()}, "seed": SEED,
                             "excluded": sorted(excluded), "code": inputs(source), "snapshots": snapshot_files(source, jobs),
                             "model": MODEL, "temperature": TEMPERATURE, "max_output_tokens": MAX_OUTPUT_TOKENS,
                             "tool_limit": DEFAULT_TOOL_LIMIT, "model_limit": DEFAULT_MODEL_LIMIT, "thinking": False,
                             "auto_retries": 0})
    print(json.dumps({"jobs": jobs, "eligible_pool": {k: len(v) for k, v in pool.items()}}), flush=True)


def check_plan(source):
    plan = load(OUT / "plan.json")
    require(plan["code"] == inputs(source) and plan["snapshots"] == snapshot_files(source, plan["jobs"]), "Frozen input changed")
    require(not set(plan["excluded"]) & {j["case"] for j in plan["jobs"]}, "Prior case leaked into the cohort")
    return plan


def online(source):
    plan = check_plan(source)

    def pair(item):
        case = item["case"]
        for arm in item["arms"]:
            folder = target(OUT, case, arm)
            if (folder / "result.json").is_file():
                continue
            try:
                require(not folder.exists(), "Incomplete prior dispatch exists")
                row = dispatch(source, case, folder, symmetric=arm == "symmetric")
            except Exception as error:
                row = failed_result(case, arm, folder, type(error).__name__)
            print(json.dumps({"case": case, "arm": arm, "status": row["status"], "models": row.get("models")}), flush=True)

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(pair, plan["jobs"]))


def inspect_alternatives(trace, reviews):
    from evidence_ledger import EvidenceLedger
    from symmetric_placement_review import resolve_scope_disagreement

    results = []
    for event in reviews:
        if not event.get("alternate_supported"):
            continue
        ledger = EvidenceLedger(trace["metadata"]["namespace"])
        for step in trace["steps"]:
            if step["step_id"] < event["round"] and step["action_type"] == "tool":
                ledger.append(SimpleNamespace(**step))
        audit, verified = resolve_scope_disagreement(ledger, event["lead_candidate"], event["reviewed_candidate"],
                                                        event["draft"]["top_3_predictions"])
        results.append({"round": event["round"], "verified_for_release": bool(verified), "audit": audit,
                        "actual_symmetric_release": bool(event.get("scope_resolution")), "candidate": event["lead_candidate"]})
    return results


def score(source):
    from evaluation import prediction_scores

    plan = check_plan(source)
    require(all((target(OUT, job["case"], arm) / "result.json").is_file()
                for job in plan["jobs"] for arm in ARMS), "Both arms must finish before labels are read")
    pairs = []
    for item in plan["jobs"]:
        case = item["case"]
        label = load(source / "benchmark" / case / "metadata.json")["result"]
        pair = {"case": case, "stratum": item["stratum"], "label": label}
        prompts = []
        for arm in ARMS:
            folder = target(OUT, case, arm)
            result = load(folder / "result.json")
            result["scores"] = prediction_scores(result["predictions"], label)
            if (folder / "trace.json").is_file():
                trace = load(folder / "trace.json")
                prompts.append(trace["steps"][0]["prompt_sha256"])
                require(result["models"] <= DEFAULT_MODEL_LIMIT and result["tools"] <= DEFAULT_TOOL_LIMIT, "Budget exceeded")
                result["alternatives"] = inspect_alternatives(trace, result.get("reviews", []))
                for record in result["alternatives"]:
                    record["lead_correct"] = bool(prediction_scores([record["candidate"]], label)["JRA"])
            pair[arm] = result
        require(len(set(prompts)) <= 1, "Initial prompts do not match")
        pair["initial_prompts_equal"] = len(prompts) == 2
        pairs.append(pair)
    totals = {}
    for arm in ARMS:
        rows = [pair[arm] for pair in pairs]
        checks = [record for row in rows for record in row.get("alternatives", [])]
        eligible = [record for record in checks if record["verified_for_release"]]
        fired = [record for record in checks if record["actual_symmetric_release"]]
        totals[arm] = {"correct": sum(bool(row["scores"]["JRA"]) for row in rows),
                       "wrong": sum(row["status"] == "accept" and not row["scores"]["JRA"] for row in rows),
                       "statuses": dict(Counter(row["status"] for row in rows)),
                       "tools": sum(row.get("tools", 0) for row in rows), "models": sum(row.get("models", row.get("model_calls", 0)) for row in rows),
                       "alternate_reviews": len(checks), "verified_release_opportunities": len(eligible),
                       "correct_release_opportunities": sum(row["lead_correct"] for row in eligible),
                       "actual_symmetric_releases": len(fired), "correct_symmetric_releases": sum(row["lead_correct"] for row in fired)}
    save(OUT / "summary.json", {"totals": totals, "pairs": pairs})
    print(json.dumps(totals), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    {"prepare": prepare, "online": online, "score": score}[args.phase](source)
