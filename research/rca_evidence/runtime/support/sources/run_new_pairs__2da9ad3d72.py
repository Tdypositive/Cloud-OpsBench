"""Frozen paired evaluation on cases not previously run in this conversation."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "v2.10通用预算"), str(ROOT / "v2.6整批回归")]

from run_v210 import DEFAULT_TOOL_LIMIT, DEFAULT_MODEL_LIMIT, diagnose, client, record_decision, require, save, sha
from budget_model import BudgetModel
from run_batch import dependencies
from run_pilot import Snapshot
from run_paired_evaluation import MODEL, TEMPERATURE, MAX_OUTPUT_TOKENS, failed_result, summarize
from run_stopping import load

ARMS = ("native_skill", "v210")
SEED = "new-paired-2026-12-01-1"
STRATA = (
    ("selector", "service", "service_selector_mismatch"),
    ("account", "admission", "missing_service_account"),
    ("quota", "admission", "namespace_cpu_quota_exceeded"),
    ("probe", "runtime", "liveness_probe_incorrect_port"),
    ("affinity", "scheduling", "node_affinity_mismatch"),
    ("dns", "startup", "image_registry_dns_failure"),
    ("other_startup", "startup", None),
    ("other_runtime", "runtime", None),
)


def fingerprints(source):
    paths = [HERE / "run_new_pairs.py", HERE / "实验协议.md"]
    for directory in ("v2.10通用预算", "v2.9取证路径修复", "v2.8证据修复", "v2.7通用证据改进"):
        paths.extend(sorted((ROOT / directory).glob("*.py")))
    native = source / "agents/cloudops_skill_agent/harness"
    paths.extend((native / "context.py", native / "system_prompt.md"))
    paths.extend(sorted((native / "skills/boutique").glob("*.yaml")))
    return dependencies(source) | {str(p): sha(p.read_bytes()) for p in paths}


def exclusions():
    used = {"boutique/service/50", "boutique/service/51", "boutique/admission/4",
            "boutique/admission/12", "boutique/admission/13", "boutique/scheduling/90"}
    for path in ROOT.rglob("trace.json"):
        for parent in path.parents:
            match = re.fullmatch(r"boutique_([a-z_]+)_(\d+)", parent.name)
            if match:
                used.add(f"boutique/{match[1]}/{match[2]}")
                break
    return used


def prepare(source, out):
    excluded = exclusions()
    known = {root for _, _, root in STRATA if root}
    selected, labels, populations = [], {}, {}
    for stratum, category, mechanism in STRATA:
        choices = []
        for file in (source / "benchmark/boutique" / category).glob("*/metadata.json"):
            key = f"boutique/{category}/{file.parent.name}"
            if key in excluded or key in labels:
                continue
            target = load(file)["result"]
            root_cause = target["root_cause"]
            if (mechanism is not None and root_cause == mechanism) or (mechanism is None and root_cause not in known):
                choices.append((key, file, target))
        require(choices, f"No case available for {stratum}")
        populations[stratum] = len(choices)
        key, file, target = min(choices, key=lambda item: sha(f"{SEED}:{item[0]}".encode()))
        selected.append(key)
        labels[key] = {"stratum": stratum, "target": {p: target[p] for p in ("fault_object", "root_cause")},
                       "metadata_sha256": sha(file.read_bytes())}
    order = sorted(selected, key=lambda key: sha(f"{SEED}:order:{key}".encode()))
    plan = [{"case": key, "arms": list(ARMS if i % 2 == 0 else reversed(ARMS))} for i, key in enumerate(order)]
    snap_files = [source / "benchmark" / key / name for key in order
                  for name in ("metadata.json", "tool_cache.json", "raw_data/logs.json")]
    save(out / "online_plan.json", {"source": str(source), "jobs": plan, "model": MODEL, "temperature": TEMPERATURE,
                                  "model_limit": DEFAULT_MODEL_LIMIT, "tool_limit": DEFAULT_TOOL_LIMIT,
                                  "max_output_tokens": MAX_OUTPUT_TOKENS, "source_files": fingerprints(source),
                                  "snapshot_files": {str(p): sha(p.read_bytes()) for p in snap_files if p.is_file()}})
    save(out / "offline_labels.json", {"seed": SEED, "exclusions": sorted(excluded),
                                      "eligible_by_stratum": populations, "labels": labels})
    print(json.dumps({"cases": order, "runs": len(order) * 2}), flush=True)


class NativeTools:
    def __init__(self, backend, state):
        self.backend, self.state, self.calls = backend, state, 0

    def execute(self, tool, arguments):
        if self.calls >= DEFAULT_TOOL_LIMIT:
            self.state.finished = True
            self.state.stop_reason = "max_steps"
            return {"success": False, "observation": None, "error": "Tool budget exhausted", "latency": None}
        self.calls += 1
        return self.backend.execute(tool, arguments)


class NativeCapture:
    def save_case_state(self, _state):
        pass


def native_run(source, key, folder, skills):
    from harness.context import ContextBuilder
    from harness.harness import CloudOpsHarness
    from runtime.contracts import build_expected_output
    from runtime.core import CaseState, OutputParser, ToolExecutor
    from tools.cloudops import render_tools_description

    snap = Snapshot(source, key)
    question = (f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snap.public['query']}'. "
                "Diagnose the root cause of this incident.")
    state = CaseState("case", "boutique", question, max_steps=DEFAULT_MODEL_LIMIT, metadata={"namespace": snap.namespace})
    parser = OutputParser()
    context = ContextBuilder.from_system_prompt(render_tools_description(snap.registry), skills, build_expected_output("boutique"))
    tools = NativeTools(ToolExecutor(snap.registry), state)
    with client() as sdk:
        model = BudgetModel(sdk, state, folder / "model.jsonl")
        CloudOpsHarness(context, model, parser, tools, NativeCapture(), skills).run_case(state)
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    payload = json.loads(state.final_answer) if status == "accept" else None
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    args = {"accepted_payload": payload, "validate_submit": parser.validate_submit_payload} if payload else {}
    record = record_decision(trace, "abstain" if status == "run_failure" else status, **args)
    if status == "run_failure":
        record.update(decision=status, stop_reason=status)
    save(folder / "trace.json", record)
    return status, tools.calls, None


def run_arm(source, key, arm, folder, skills):
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation

    folder.mkdir(parents=True, exist_ok=False)
    if arm == "native_skill":
        status, tool_calls, diagnosis = native_run(source, key, folder, skills)
    else:
        result, _ = diagnose(source, key, folder)
        status, tool_calls, diagnosis = result["decision"], result["tool_calls"], result["diagnosis"]
    answer, _ = extract_final_answer_payload(read_agent_case_for_evaluation(folder / "trace.json"))
    require(bool(answer) == (status == "accept"), "Official reader disagrees with terminal")
    records = [json.loads(s) for s in (folder / "model.jsonl").read_text(encoding="utf-8").splitlines()]
    require(len(records) <= DEFAULT_MODEL_LIMIT and tool_calls <= DEFAULT_TOOL_LIMIT, "Budget exceeded")
    return {"case": key, "arm": arm, "status": status, "accepted": bool(answer),
            "predictions": (answer or {}).get("top_3_predictions", []),
            "tool_calls": tool_calls, "model_calls": len(records), "diagnosis": diagnosis,
            "known_tokens": sum((x.get("usage") or {}).get("total_tokens", 0) for x in records),
            "unknown_usage_requests": sum(x.get("usage") is None for x in records)}


def output(out, key, arm):
    return out / "runs" / key.replace("/", "_") / arm


def online(source, out, workers):
    from runtime.skills import SymptomDagRegistry

    plan = load(out / "online_plan.json")
    require(plan["source"] == str(source) and plan["source_files"] == fingerprints(source), "Frozen source changed")
    require(all(sha(Path(p).read_bytes()) == h for p, h in plan["snapshot_files"].items()), "Frozen snapshot changed")
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")

    def pair(job):
        key = job["case"]
        for arm in job["arms"]:
            folder = output(out, key, arm)
            if (folder / "result.json").is_file():
                continue
            try:
                require(not folder.exists(), "An earlier dispatch exists")
                result = run_arm(source, key, arm, folder, skills)
            except Exception as exc:
                result = failed_result(key, arm, folder, type(exc).__name__)
            else:
                save(folder / "result.json", result)
            print(json.dumps({k: result[k] for k in ("case", "arm", "status", "model_calls", "tool_calls")}), flush=True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(pair, plan["jobs"]))


def score(source, out):
    from evaluation import prediction_scores

    plan = load(out / "online_plan.json")
    labels = load(out / "offline_labels.json")["labels"]
    output_rows, pairs = [], []
    for job in plan["jobs"]:
        key = job["case"]
        label = labels[key]
        require(sha((source / "benchmark" / key / "metadata.json").read_bytes()) == label["metadata_sha256"],
                "Label changed")
        paired = {"case": key, "stratum": label["stratum"], "official": label["target"]}
        for arm in ARMS:
            row = load(output(out, key, arm) / "result.json")
            row["scores"] = prediction_scores(row["predictions"], label["target"])
            candidate = (row.get("diagnosis") or {}).get("candidate")
            row["candidate_correct"] = bool(candidate and prediction_scores([candidate], label["target"])["JRA"])
            paired[f"{arm}_correct"] = bool(row["scores"]["JRA"])
            paired[f"{arm}_status"] = row["status"]
            output_rows.append(row)
        pairs.append(paired)
    total = {arm: summarize([r for r in output_rows if r["arm"] == arm]) for arm in ARMS}
    paired_counts = {"both": sum(p["native_skill_correct"] and p["v210_correct"] for p in pairs),
                     "native_only": sum(p["native_skill_correct"] and not p["v210_correct"] for p in pairs),
                     "v210_only": sum(p["v210_correct"] and not p["native_skill_correct"] for p in pairs),
                     "neither": sum(not (p["native_skill_correct"] or p["v210_correct"]) for p in pairs)}
    save(out / "summary.json", {"overall": total, "paired_counts": paired_counts, "pairs": pairs, "rows": output_rows})
    print(json.dumps({"overall": total, "paired_counts": paired_counts}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--workers", type=int, choices=(1, 2, 3, 4), default=4)
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    if args.phase == "prepare":
        prepare(source, out)
    elif args.phase == "online":
        online(source, out, args.workers)
    else:
        score(source, out)


if __name__ == "__main__":
    main()
