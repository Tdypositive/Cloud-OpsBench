"""Compare a scoped placement verdict across three fresh snapshot prefixes."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "新快照冲突核验对照预实验"
PROTO = HERE.parent / "备选解释作用阶段预实验"
OUT = HERE / "results"
SEED = "v30-placement-phase-prospective-20261206-v1"
sys.path[:0] = [str(PREVIOUS), str(PROTO)]

import run_new_conflicts as prior
from conflict_evidence import ConflictEvidenceHooks
from placement_phase import PlacementPhaseHooks, SNAPSHOT_PLACEMENT
from run_pairs import load, require, save, sha
from run_new_batch import previous_cases
from runtime.core import OutputParser

common = prior.common
ARMS = ("baseline", "snapshot", "incident")
QUOTAS = {"blocked": 2, "no_match": 1}


def screen(folder):
    category = prior.group(folder)
    if category == "no_matching_node":
        return "no_match"
    if category != "other_blocker":
        return None
    cache = load(folder / "tool_cache.json")
    raw_cluster = cache.get("GetClusterConfiguration:{}") or cache.get("GetClusterConfiguration")
    cluster = prior.cluster_snapshot(json.dumps(raw_cluster) if isinstance(raw_cluster, dict) else raw_cluster)
    for key, raw in cache.items():
        if (not key.startswith("DescribeResource:") or not isinstance(raw, str)
                or json.loads(key.partition(":")[2]).get("resource_type") not in ("pod", "pods", "po")):
            continue
        pod = prior.described_pod(raw)
        events = pod["scheduler_events"]
        values = prior.displayed_values(raw, "Node-Selectors")
        if pod["status"] != "Pending" or not values or not events:
            continue
        reason = " ".join(events[-1]["restrictions"]).casefold()
        selector = prior.label_map(",".join(values))
        tolerations = prior.parse_tolerations(raw)
        if not selector or tolerations is None or "untolerated taint" not in reason or "affinity/selector" not in reason:
            continue
        matching = [n for n in cluster["nodes"] if all(n["labels"].get(k) == v for k, v in selector.items())]
        if matching and all(any(taint[0] != prior.UNSCHEDULABLE and taint[2] in ("NoSchedule", "NoExecute")
                                and not prior.tolerated(taint, tolerations)
                                for taint in (prior.parse_node_taints(node["taints"]) or ())) for node in matching):
            return "blocked"
    return None


def files():
    extra = (Path(__file__), HERE / "预实验协议.md", PREVIOUS / "run_new_conflicts.py",
             PROTO / "placement_phase.py", PROTO / "results/plan.json", common.STUDY / "研究方案v3.0_统一版.md")
    return prior.files() | {str(p): sha(p.read_bytes()) for p in extra}


def previously_exposed():
    exposed = previous_cases()
    pattern = re.compile(r"\bboutique(?:/|_|\\+)([a-z_]+?)(?:/|_|\\+)(\d+)\b")
    inventories = {"eligible", "eligible_cases", "eligible_by_stratum", "candidate_pool", "population"}
    for root in (common.STUDY, common.STUDY.parent / "cloudopsbench_path_audit"):
        for glob in ("*.py", "*.md", "*plan.json", "manifest.json"):
            for path in root.rglob(glob):
                if path.name == "CASE_PATHS.md" or HERE in path.parents:
                    continue
                value = load(path) if path.suffix == ".json" else None
                if isinstance(value, dict):
                    eligibility = value.get("pool")
                    is_inventory = "jobs" in value and isinstance(eligibility, dict) and all(
                        isinstance(group, list) and all(isinstance(case, str) for case in group)
                        for group in eligibility.values())
                    names = inventories | ({"pool"} if is_inventory else set())
                    content = json.dumps({key: item for key, item in value.items() if key not in names})
                else:
                    content = path.read_text(encoding="utf-8", errors="replace")
                exposed.update(f"boutique/{group}/{index}" for group, index in pattern.findall(content))
    return exposed


def prepare():
    used = previously_exposed()
    pools = {code: [] for code in QUOTAS}
    for folder in (common.SOURCE / "benchmark/boutique/scheduling").iterdir():
        case = f"boutique/scheduling/{folder.name}"
        if (not folder.name.isdecimal() or case in used
                or not all((folder / name).is_file() for name in ("tool_cache.json", "metadata.json", "raw_data/logs.json"))):
            continue
        if category := screen(folder):
            pools[category].append(case)
    jobs = []
    for group, count in QUOTAS.items():
        require(len(pools[group]) >= count, f"Too few unused examples in {group}")
        ordered = sorted(pools[group], key=lambda case: sha(f"{SEED}:{case}".encode()))
        jobs.extend({"case": case, "group": group} for case in ordered[:count])
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"jobs": jobs, "eligible": {k: sorted(v) for k, v in pools.items()}, "excluded": sorted(used),
                             "files": files(), "snapshot_inputs": common.snapshot_files(common.SOURCE, jobs),
                             "settings": common.SETTINGS, "seed": SEED})
    print(json.dumps({"jobs": jobs, "available": {k: len(v) for k, v in pools.items()}}), flush=True)


def checked():
    plan = load(OUT / "plan.json")
    require(plan["files"] == files() and plan["seed"] == SEED and plan["settings"] == common.SETTINGS
            and plan["snapshot_inputs"] == common.snapshot_files(common.SOURCE, plan["jobs"]), "Frozen inputs changed")
    return plan


def target(case):
    return OUT / case.replace("/", "_")


def evaluate_arms(case, native, path):
    trace = load(path / "native/trace.json")
    submit = next(step for step in trace["steps"] if step["action_type"] == "submit" and not step["error"])
    index, draft = submit["step_id"], submit["action_input"]
    require(OutputParser().validate_submit_payload(draft) is None, "Invalid native payload")
    snapshot = common.Snapshot(common.SOURCE, case)
    data = [step for step in trace["steps"] if step["step_id"] < index and step["action_type"] == "tool"]
    description = common.render_tools_description(snapshot.registry)
    base = common.ToolExecutor(snapshot.registry)
    recordings = {}
    outcomes = {}
    for arm in ARMS:
        ledger = common.EvidenceLedger(snapshot.namespace)
        for step in data:
            ledger.append(SimpleNamespace(**step))
        state = common.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                                 max_steps=common.DEFAULT_MODEL_LIMIT, current_step=index-1)

        def execute(tool, args):
            key = tool, json.dumps(args, sort_keys=True)
            if arm == "baseline" and key not in recordings:
                recordings[key] = base.execute(tool, args)
            require(key in recordings, "A scope-only arm tried to change the tool inputs")
            return recordings[key]

        tools = common.SnapshotTools(SimpleNamespace(execute=execute), state, ledger, snapshot.registry)
        tools.calls = native["tool_calls"]
        review = common.FrozenReview(path / "review.jsonl")
        agent = SimpleNamespace(model=review, remaining=common.DEFAULT_MODEL_LIMIT - native["model_calls"] - 1)
        args = (ledger, tools, agent, snapshot.registry, description)
        if arm == "baseline":
            hooks = ConflictEvidenceHooks(*args, review_model=review)
        else:
            goal = SNAPSHOT_PLACEMENT if arm == "snapshot" else "reported_incident"
            hooks = PlacementPhaseHooks(*args, review_model=review, attribution_goal=goal)
        hooks.repair_used = True
        step = common.StepRecord(index, "", "", action_type="submit", action_name="Submit", action_input=draft,
                                  final_answer=json.dumps(draft, ensure_ascii=False))
        output = hooks.after_action(state, step)
        event, = hooks.events
        accepted = output.action_type == "submit"
        require(len(review.records) == 1 and tools.calls == native["tool_calls"] + len(recordings)
                and tools.calls <= common.DEFAULT_TOOL_LIMIT and accepted == (event["decision"] == "accept"),
                "Review or tool paths differed")
        outcomes[arm] = {"accepted": accepted, "event": event, "predictions": (
            json.loads(output.final_answer)["top_3_predictions"] if accepted else [])}
    return outcomes, len(recordings)


def online():
    plan = checked()
    common.run_pairs.DEFAULT_MODEL_LIMIT = common.SETTINGS["native_model_limit"]
    skills = common.SymptomDagRegistry.load(common.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")

    def run(job):
        case = job["case"]
        path = target(case)
        if (path / "result.json").is_file():
            return
        native_path = path / "native"
        native_result = native_path / "result.json"
        if native_result.is_file():
            native = load(native_result)
        else:
            native = common.run_pairs.dispatch(common.SOURCE, case, False, native_path, skills)
            save(native_result, native)
        blank = {"accepted": False, "event": None, "predictions": []}
        row = job | {"native": native, "review": None, "arms": dict.fromkeys(ARMS, blank), "supplemental_queries": 0}
        if native["accepted"]:
            row["review"] = common.shared_review(common.SOURCE, case, native_path, native["predictions"])
            row["arms"], row["supplemental_queries"] = evaluate_arms(case, native, path)
        logs = (native_path / "model.jsonl", path / "review.jsonl")
        records = [item for log in logs for item in common.journal(log)]
        row["model_calls"] = len(records)
        row["artifacts"] = {str(p): sha(p.read_bytes()) for p in
                            (*logs, native_result, native_path / "trace.json") if p.is_file()}
        require(len(records) == native["model_calls"] + int(native["accepted"]) <= common.DEFAULT_MODEL_LIMIT,
                "Model budget changed")
        save(path / "result.json", row)
        print(json.dumps({"case": case, "verdict": (row["arms"]["snapshot"]["event"] or {}).get("verdict"),
                          "submitted": {arm: value["accepted"] for arm, value in row["arms"].items()},
                          "model_calls": len(records)}), flush=True)

    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, plan["jobs"]))


def score():
    plan = checked()
    rows = [load(target(job["case"]) / "result.json") for job in plan["jobs"]]
    for row, job in zip(rows, plan["jobs"], strict=True):
        require(row["case"] == job["case"] and all(sha(Path(p).read_bytes()) == digest for p, digest in row["artifacts"].items()),
                "A frozen trace changed")
        label = load(common.SOURCE / "benchmark" / row["case"] / "metadata.json")["result"]
        row["label"] = label
        for result in (row["native"], row["arms"]["baseline"], row["arms"]["snapshot"]):
            result["correct"] = int(common.prediction_scores(result["predictions"], label)["JRA"])
    outcomes = {
        name: [row["native"] if name == "native" else row["arms"][name] for row in rows]
        for name in ("native", "baseline", "snapshot")}
    metrics = {arm: {"correct": sum(r["correct"] for r in results),
                     "wrong": sum(r["accepted"] and not r["correct"] for r in results)}
               for arm, results in outcomes.items()}
    metrics.update(phase_triggered=[r["case"] for r in rows if (r["arms"]["snapshot"]["event"] or {}).get("placement_phase_boundaries")],
                   snapshot_new_submits=[r["case"] for r in rows if r["arms"]["snapshot"]["accepted"]
                                         and not r["arms"]["baseline"]["accepted"]],
                   incident_changes=[r["case"] for r in rows if
                                     r["arms"]["incident"]["accepted"] != r["arms"]["baseline"]["accepted"]],
                   model_calls=sum(r["model_calls"] for r in rows),
                   tool_calls=sum(r["native"]["tool_calls"] + r["supplemental_queries"] for r in rows))
    save(OUT / "summary.json", {"cases": rows, "metrics": metrics})
    print(json.dumps(metrics), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[cli.parse_args().phase]()
