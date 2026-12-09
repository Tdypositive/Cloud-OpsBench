"""Evaluate v2.6 on the unchanged twelve-case development cohort."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
PAIRED = PARENT / "准确率与基线配对评估"
ARCHIVE = PAIRED / "results"
sys.path[:0] = [str(PARENT), str(PAIRED), str(PARENT / "v2.6覆盖恢复回归"),
                str(PARENT / "端到端诊断预实验"), str(PARENT / "集成预实验"),
                str(PARENT / "证据摘要回归预实验"), str(PARENT / "真实LLM停止预实验"),
                str(PARENT / "真实LLM预实验")]

from run_end_to_end import TraceCapture, client
from run_paired_evaluation import MODEL_LIMIT, TOOL_LIMIT, MAX_OUTPUT_TOKENS, Model, failed_result, summarize
from run_pilot import Snapshot, record_decision, require, sha
from run_stopping import MODEL, TEMPERATURE, load, save


def dependencies(source):
    paths = [HERE / name for name in ("run_batch.py", "回归协议.md")]
    paths += [PARENT / name for name in (
        "后续实验验证路线.md", "研究方案v2.6_覆盖恢复修订.md", "run_pilot.py",
        "准确率与基线配对评估/run_paired_evaluation.py", "v2.6覆盖恢复回归/coverage_control.py",
        "端到端诊断预实验/live_control.py", "端到端诊断预实验/run_end_to_end.py", "集成预实验/controller.py",
        "证据摘要回归预实验/run_summary_regression.py", "真实LLM停止预实验/run_stopping.py",
        "真实LLM停止预实验/prefixes.py",
    )]
    paths += [PARENT.parent / "cloudopsbench_path_audit" / name for name in (
        "audit_cold_start.py", "audit_attribution.py", "evidence_semantics.py")]
    paths += [source / "agents/cloudops_skill_agent" / name for name in (
        "evaluation.py", "harness/harness.py", "harness/hooks.py", "runtime/core.py",
        "tools/snapshot.py", "tools/cloudops.py")]
    return {str(path): sha(path.read_bytes()) for path in paths}


def prepare(source, out):
    previous = ARCHIVE / "online_plan.json"
    archived = load(previous)
    require(archived["source"] == str(source), "Source differs from archived comparison")
    settings = {"model": MODEL, "temperature": TEMPERATURE, "thinking": False, "model_limit": MODEL_LIMIT,
                "tool_limit": TOOL_LIMIT, "max_output_tokens": MAX_OUTPUT_TOKENS, "retries": 0}
    require(all(archived[key] == value for key, value in settings.items()), "Online budget or model drift")
    ids = [item["id"] for item in archived["cases"]]
    require(len(ids) == len(set(ids)) == 12, "Frozen cohort must be twelve distinct cases")
    benchmark = source / "benchmark"
    snapshots = {code: sha((benchmark / code / "tool_cache.json").read_bytes()) for code in ids}
    save(out / "online_plan.json", {"source": str(source), "case_ids": ids, **settings,
                                  "prior_online_plan_sha256": sha(previous.read_bytes()),
                                  "archive_score_sha256": sha((ARCHIVE / "score_summary.json").read_bytes()),
                                  "source_files": dependencies(source), "snapshot_hashes": snapshots})
    print(json.dumps({"cases": len(ids), "new_arms": ["v26"], "settings": settings}), flush=True)


def case_folder(out, case_id):
    return out / "runs" / case_id.replace("/", "_") / "v26"


def run_case(case_id, source, target):
    from controller import ToolBridge
    from coverage_control import CoverageControl
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from harness.harness import CloudOpsHarness
    from runtime.core import CaseState, OutputParser

    target.mkdir(parents=True, exist_ok=False)
    snap = Snapshot(source, case_id)
    hook = CoverageControl(snap.public)
    require(not (hook.workload or hook.links or hook.discovery), "Cold start has preloaded evidence")
    question = (f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snap.public['query']}'. "
                "Diagnose the root cause of this incident.")
    state = CaseState("case", "boutique", question, max_steps=MODEL_LIMIT, metadata={"namespace": snap.namespace})
    parser, tools, capture = OutputParser(), ToolBridge(snap.registry, hook), TraceCapture(hook)
    with client() as sdk:
        model = Model(sdk, state, target / "model.jsonl", hook)
        CloudOpsHarness(hook, model, parser, tools, capture, None, hooks=hook).run_case(state)
    status = hook.terminal or state.stop_reason or "max_steps"
    payload = json.loads(state.final_answer) if status == "accept" else None
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    trace.update(proposed_diagnosis=hook.draft, controller_events=hook.timeline, discovery_candidates=hook.discovery,
                 final_evidence=hook.final_case["observations"] if hook.final_case else None)
    kwargs = {"accepted_payload": payload, "validate_submit": parser.validate_submit_payload} if payload else {}
    trace = record_decision(trace, "abstain" if status == "run_failure" else status, **kwargs)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    save(target / "trace.json", trace)
    answer, origin = extract_final_answer_payload(read_agent_case_for_evaluation(target / "trace.json"))
    require(bool(answer) == (status == "accept"), "Official reader and terminal disagree")
    model_calls, tool_calls = len(model.records), len(tools.calls)
    require(model_calls <= MODEL_LIMIT and tool_calls <= TOOL_LIMIT, "Frozen budget exceeded")
    event = hook.timeline[-1] if hook.timeline else {}
    return {
        "case": case_id, "arm": "v26", "status": status, "predictions": (answer or {}).get("top_3_predictions", []),
        "accepted": bool(answer), "answer_source": origin, "target_candidate": hook.workload,
        "target_discovery": hook.discovery.get(hook.workload), "terminal_reason": event.get("reason"),
        "summary_verification_failure": event.get("summary_verification_failure"),
        "references_attached": event.get("references_attached", []),
        "candidate_revision": hook.review_feedback is not None,
        "model_calls": model_calls, "tool_calls": tool_calls,
        "known_tokens": sum((item.get("usage") or {}).get("total_tokens", 0) for item in model.records),
        "unknown_usage_requests": sum(item.get("usage") is None for item in model.records),
    }


def online(source, out, workers):
    plan = load(out / "online_plan.json")
    require(plan["source"] == str(source) and plan["source_files"] == dependencies(source), "Frozen sources changed")
    require(sha((ARCHIVE / "online_plan.json").read_bytes()) == plan["prior_online_plan_sha256"],
            "Archived cases changed")
    require(all(sha((source / "benchmark" / key / "tool_cache.json").read_bytes()) == digest
                for key, digest in plan["snapshot_hashes"].items()), "A snapshot changed")

    def execute(case_id):
        target = case_folder(out, case_id)
        if (target / "result.json").is_file():
            return
        try:
            require(not target.exists(), "Previously dispatched incomplete run")
            result = run_case(case_id, source, target)
        except Exception as exc:
            result = failed_result(case_id, "v26", target, type(exc).__name__)
        else:
            save(target / "result.json", result)
        print(json.dumps({key: result[key] for key in
                         ("case", "status", "model_calls", "tool_calls", "known_tokens")}), flush=True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(execute, plan["case_ids"]))


def prior_target(case_id):
    archived = ARCHIVE / "runs" / case_id.replace("/", "_") / "v25" / "trace.json"
    if not archived.is_file():
        return None
    trace = load(archived)
    return next((item["evidence_after"]["selected_workload"] for item in trace.get("controller_events", [])
                 if item.get("evidence_after", {}).get("selected_workload")), None)


def pair_counts(rows, old_metric):
    return {
        "both_correct": sum(row[old_metric] and row["v26_correct"] for row in rows),
        "old_only": sum(row[old_metric] and not row["v26_correct"] for row in rows),
        "v26_only": sum(row["v26_correct"] and not row[old_metric] for row in rows),
        "neither": sum(not (row[old_metric] or row["v26_correct"]) for row in rows),
    }


def score(source, out):
    from evaluation import prediction_scores

    plan = load(out / "online_plan.json")
    require(sha((ARCHIVE / "score_summary.json").read_bytes()) == plan["archive_score_sha256"],
            "The archived score file changed")
    archived = load(ARCHIVE / "score_summary.json")
    earlier = {row["case"]: row for row in archived["pairs"]}
    labels = load(ARCHIVE / "offline_labels.json")["labels"]
    rows, pairs = [], []
    for key in plan["case_ids"]:
        label = labels[key]
        require(sha((source / "benchmark" / key / "metadata.json").read_bytes()) == label["metadata_hash"],
                "An official scoring label changed")
        result = load(case_folder(out, key) / "result.json")
        result.update(scores=prediction_scores(result["predictions"], label["result"]), stratum=label["stratum"])
        rows.append(result)
        pairs.append({"case": key, "stratum": label["stratum"], "official_label": label["result"],
                      "native_correct": earlier[key]["native_correct"], "v25_correct": earlier[key]["v25_correct"],
                      "v26_correct": bool(result["scores"]["JRA"]), "v25_target_candidate": prior_target(key),
                      "v26_target_candidate": result.get("target_candidate"), "v26_status": result["status"],
                      "v26_terminal_reason": result.get("terminal_reason"), "v26_top": result["predictions"][:1]})
    totals = archived["overall"] | {"v26": summarize(rows)}
    strata = {name: values | {"v26": summarize([row for row in rows if row["stratum"] == name])}
              for name, values in archived["strata"].items()}
    discovered = {arm: sum(bool(row[f"{arm}_target_candidate"]) for row in pairs) for arm in ("v25", "v26")}
    counts = {"vs_v25": pair_counts(pairs, "v25_correct"), "vs_native": pair_counts(pairs, "native_correct")}
    report = {"overall": totals, "strata": strata, "target_candidates": discovered, "pair_counts": counts,
              "pairs": pairs, "v26_rows": rows, "archived_comparators": ["native_skill", "v25"]}
    save(out / "score_summary.json", report)
    print(json.dumps({"overall": totals, "target_candidates": discovered, "pair_counts": counts}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--workers", type=int, default=4, choices=(1, 2, 3, 4))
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
