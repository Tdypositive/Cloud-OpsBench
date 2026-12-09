"""Test the conflict-evidence hook on prospectively screened, unused snapshots."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields
import json
from pathlib import Path
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
BASELINE = HERE.parent / "双候选核验新案例预实验"
PROTOTYPE = HERE.parent / "复核冲突证据核验预实验"
BINDING = HERE.parent / "节点应用绑定预实验"
OUT = HERE / "results"
SEED = "v30-fresh-selector-conflicts-20261205"
GROUPS = ("no_matching_node", "other_blocker")
sys.path[:0] = [str(BASELINE), str(PROTOTYPE), str(BINDING)]

import run_new_disagreement as baseline
from conflict_evidence import ConflictEvidenceHooks
from evidence_ledger import described_pod
from mechanism_evidence import cluster_snapshot
from run_pairs import load, require, save, sha
from run_pilot import label_map
from scope_gate import UNSCHEDULABLE, displayed_values, parse_node_taints, parse_tolerations, tolerated
from workload_binding import WorkloadBindingHooks

common = baseline.common


def group(folder):
    cache = load(folder / "tool_cache.json")
    raw_cluster = cache.get("GetClusterConfiguration:{}") or cache.get("GetClusterConfiguration")
    cluster = cluster_snapshot(json.dumps(raw_cluster) if isinstance(raw_cluster, dict) else raw_cluster) if raw_cluster else None
    if not cluster:
        return None
    observations = []
    for key, raw in cache.items():
        if (not key.startswith("DescribeResource:") or not isinstance(raw, str)
                or json.loads(key.partition(":")[2]).get("resource_type") not in ("pod", "pods", "po")):
            continue
        pod = described_pod(raw)
        events = pod["scheduler_events"]
        values = displayed_values(raw, "Node-Selectors")
        selector = label_map(",".join(values)) if values else None
        if (not selector or pod["status"] != "Pending" or not (pod["labels"] or {}).get("app")
                or not events or events[-1]["nodes"] != cluster["count"] or any(e != events[-1] for e in events)
                or "affinity/selector" not in " ".join(events[-1]["restrictions"]).casefold()):
            continue
        matches = [node for node in cluster["nodes"] if all(node["labels"].get(k) == v for k, v in selector.items())]
        tolerations = parse_tolerations(raw)
        if not matches:
            observations.append("no_matching_node")
        elif tolerations is not None and all(any(
                effect in ("NoSchedule", "NoExecute")
                and (key == UNSCHEDULABLE or not tolerated((key, value, effect), tolerations))
                for key, value, effect in (parse_node_taints(node["taints"]) or ())) for node in matches):
            observations.append("other_blocker")
    return observations[0] if len(observations) == 1 else None


def files():
    paths = (Path(__file__), HERE / "预实验协议.md", PROTOTYPE / "conflict_evidence.py", PROTOTYPE / "results/plan.json", BINDING / "workload_binding.py",
             BASELINE / "run_new_disagreement.py", common.STUDY / "研究方案v3.0_统一版.md")
    return baseline.files() | {str(path): sha(path.read_bytes()) for path in paths}


def prepare():
    excluded = common.previously_exposed()
    eligible = {key: [] for key in GROUPS}
    for folder in sorted((common.SOURCE / "benchmark/boutique/scheduling").iterdir()):
        case = f"boutique/scheduling/{folder.name}"
        if (case in excluded or not folder.name.isdecimal()
                or not all((folder / p).is_file() for p in ("metadata.json", "tool_cache.json", "raw_data/logs.json"))):
            continue
        if stratum := group(folder):
            eligible[stratum].append(case)
    jobs = []
    for key, pool in eligible.items():
        require(len(pool) >= 2, f"Insufficient fresh examples for {key}")
        jobs.extend({"case": case, "group": key}
                    for case in sorted(pool, key=lambda name: sha(f"{SEED}:{name}".encode()))[:2])
    OUT.mkdir(exist_ok=False)
    save(OUT / "plan.json", {"jobs": jobs, "pool": eligible, "excluded": sorted(excluded), "seed": SEED,
                             "settings": common.SETTINGS, "files": files(),
                             "inputs": common.snapshot_files(common.SOURCE, jobs)})
    print(json.dumps({"jobs": jobs, "pools": {k: len(v) for k, v in eligible.items()}}), flush=True)


def checked():
    plan = load(OUT / "plan.json")
    require(plan["files"] == files() and plan["seed"] == SEED and plan["settings"] == common.SETTINGS
            and plan["inputs"] == common.snapshot_files(common.SOURCE, plan["jobs"]), "Frozen experiment changed")
    return plan


def gate_pair(case, native, folder):
    trace = load(folder / "native/trace.json")
    submit = next(item for item in trace["steps"] if item["action_type"] == "submit" and not item["error"])
    snapshot = common.Snapshot(common.SOURCE, case)
    backend = common.ToolExecutor(snapshot.registry)
    shared = {}

    def gate(enabled):
        ledger = common.EvidenceLedger(snapshot.namespace)
        for step in trace["steps"]:
            if step["step_id"] < submit["step_id"] and step["action_type"] == "tool":
                ledger.append(SimpleNamespace(**step))
        state = common.CaseState("case", "boutique", trace["question"], metadata=trace["metadata"],
                                 max_steps=common.DEFAULT_MODEL_LIMIT, current_step=submit["step_id"] - 1)

        def execute(tool, args):
            key = tool, tuple(sorted(args.items()))
            if not enabled and key not in shared:
                shared[key] = backend.execute(tool, args)
            require(key in shared, "The conflict arm cannot change preceding tool inputs")
            return shared[key]

        tools = common.SnapshotTools(SimpleNamespace(execute=execute), state, ledger, snapshot.registry)
        tools.calls = native["tool_calls"]
        review = common.FrozenReview(folder / "review.jsonl")
        model = SimpleNamespace(model=review, remaining=common.DEFAULT_MODEL_LIMIT - native["model_calls"] - 1)
        hook_type = ConflictEvidenceHooks if enabled else WorkloadBindingHooks
        hook = hook_type(ledger, tools, model, snapshot.registry, common.render_tools_description(snapshot.registry),
                         review_model=review)
        hook.repair_used = True
        original = {field.name: submit[field.name] for field in fields(common.StepRecord) if field.name in submit}
        output = hook.after_action(state, common.StepRecord(**(
            original | {"prompt": "", "final_answer": json.dumps(submit["action_input"], ensure_ascii=False)})))
        accepted = output.action_type == "submit"
        event, = hook.events
        require(accepted == (event["decision"] == "accept") and len(review.records) == 1
                and tools.calls <= common.DEFAULT_TOOL_LIMIT, "Unexpected review or tool budget")
        return {"accepted": accepted, "predictions": json.loads(output.final_answer)["top_3_predictions"] if accepted else [],
                "event": event, "supplemental_queries": tools.calls - native["tool_calls"]}

    off, on = (gate(flag) for flag in (False, True))
    require(off["supplemental_queries"] == on["supplemental_queries"] == len(shared), "Supplementary paths changed")
    return off, on


def case_folder(case):
    return OUT / case.replace("/", "_")


def online():
    plan = checked()
    common.run_pairs.DEFAULT_MODEL_LIMIT = common.SETTINGS["native_model_limit"]
    skills = common.SymptomDagRegistry.load(common.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")

    def run(job):
        case = job["case"]
        folder = case_folder(case)
        result = folder / "result.json"
        if result.is_file():
            return load(result)
        native_folder = folder / "native"
        native_file = native_folder / "result.json"
        if native_file.is_file():
            native = load(native_file)
        else:
            native = common.run_pairs.dispatch(common.SOURCE, case, False, native_folder, skills)
            save(native_file, native)
        empty = {"accepted": False, "predictions": [], "event": None, "supplemental_queries": 0}
        row = job | {"native": native, "review": None, "off": empty, "on": empty}
        if native["accepted"]:
            row["review"] = common.shared_review(common.SOURCE, case, native_folder, native["predictions"])
            row["off"], row["on"] = gate_pair(case, native, folder)
        paths = (native_folder / "trace.json", native_folder / "model.jsonl", native_file, folder / "review.jsonl")
        journal = common.journal(paths[1]) + common.journal(paths[3])
        row["model_calls"] = len(journal)
        row["model_received"] = sum(record["status"] == "received" for record in journal)
        row["artifacts"] = {str(path): sha(path.read_bytes()) for path in paths if path.is_file()}
        require(row["model_calls"] == native["model_calls"] + int(native["accepted"]) <= common.DEFAULT_MODEL_LIMIT,
                "Model budget differs")
        save(result, row)
        print(json.dumps({"case": case, "verdict": (row["on"]["event"] or {}).get("verdict"),
                          "off": row["off"]["accepted"], "on": row["on"]["accepted"],
                          "model_calls": row["model_calls"]}), flush=True)
        return row

    first, *others = plan["jobs"]
    require(run(first)["model_received"], "Model unavailable on the first case")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(run, others))


def score():
    plan = checked()
    rows = [load(case_folder(job["case"]) / "result.json") for job in plan["jobs"]]
    for row, job in zip(rows, plan["jobs"], strict=True):
        require(row["case"] == job["case"] and all(sha(Path(p).read_bytes()) == digest for p, digest in row["artifacts"].items()),
                "Raw observations changed")
        label = load(common.SOURCE / "benchmark" / row["case"] / "metadata.json")["result"]
        row["label"] = label
        for arm in ("native", "off", "on"):
            row[arm]["correct"] = int(common.prediction_scores(row[arm]["predictions"], label)["JRA"])
    counts = {}
    for arm in ("native", "off", "on"):
        counts[arm] = {"submitted": sum(r[arm]["accepted"] for r in rows),
                       "correct": sum(r[arm]["correct"] for r in rows),
                       "wrong": sum(r[arm]["accepted"] and not r[arm]["correct"] for r in rows)}
    metrics = {"arms": counts, "review_conflicts": sum((r["on"]["event"] or {}).get("verdict") == "conflict" for r in rows),
               "conflict_resolutions": sum(bool((r["on"]["event"] or {}).get("conflict_resolution")) for r in rows),
               "changed_submissions": [r["case"] for r in rows if r["off"]["accepted"] != r["on"]["accepted"]],
               "model_calls": sum(r["model_calls"] for r in rows), "tool_calls": sum(
                   r["native"]["tool_calls"] + r["off"]["supplemental_queries"] for r in rows)}
    save(OUT / "summary.json", {"cases": rows, "metrics": metrics})
    print(json.dumps(metrics), flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[cli.parse_args().phase]()
