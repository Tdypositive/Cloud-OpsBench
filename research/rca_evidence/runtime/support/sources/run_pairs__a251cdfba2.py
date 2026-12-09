"""Cold-start paired integration check of CDEA suggestions in a native agent."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / name) for name in
               ("v2.10通用预算", "新案例配对验证", "CDEA统一选查", "CDEA证据缺口改进")]
from run_v210 import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, Snapshot, client, record_decision, require, save, sha
from budget_model import BudgetModel
from run_new_pairs import NativeCapture, NativeTools
from run_paired_evaluation import failed_result
from run_stopping import load

CASES = ("boutique/admission/8", "boutique/startup/1")


def dispatch(source, key, enabled, path, skills):
    from advisor import CDEAAdvisor
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from harness.context import ContextBuilder
    from harness.harness import CloudOpsHarness
    from runtime.contracts import build_expected_output
    from runtime.core import CaseState, OutputParser, ToolExecutor
    from tools.cloudops import render_tools_description

    path.mkdir(parents=True, exist_ok=False)
    snap = Snapshot(source, key)
    question = (f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snap.public['query']}'. "
                "Diagnose the root cause of this incident.")
    state = CaseState("case", "boutique", question, max_steps=DEFAULT_MODEL_LIMIT, metadata={"namespace": snap.namespace})
    parser = OutputParser()
    tools = NativeTools(ToolExecutor(snap.registry), state)
    base = ContextBuilder.from_system_prompt(render_tools_description(snap.registry), skills,
                                            build_expected_output("boutique"))
    context = CDEAAdvisor(base, snap.registry, tools) if enabled else base
    with client() as sdk:
        model = BudgetModel(sdk, state, path / "model.jsonl")
        CloudOpsHarness(context, model, parser, tools, NativeCapture(), skills).run_case(state)
    decision = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    payload = json.loads(state.final_answer) if decision == "accept" else None
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    kwargs = {"accepted_payload": payload, "validate_submit": parser.validate_submit_payload} if payload else {}
    trace = record_decision(trace, "abstain" if decision == "run_failure" else decision, **kwargs)
    if decision == "run_failure":
        trace.update(decision=decision, stop_reason=decision)
    save(path / "trace.json", trace)
    advice = context.records if enabled else []
    if enabled:
        save(path / "advice.json", advice)
    answer, _ = extract_final_answer_payload(read_agent_case_for_evaluation(path / "trace.json"))
    require(bool(answer) == (decision == "accept"), "Official reader differs from runtime")
    require(tools.calls <= DEFAULT_TOOL_LIMIT and len(model.records) <= DEFAULT_MODEL_LIMIT, "Budget exceeded")
    steps = {step["step_id"]: step for step in trace["steps"]}
    recommendations = [row for row in advice if row["recommended"]]
    followed = sum(
        (step := steps.get(row["round"], {})).get("action_name") == row["recommended"]["tool"]
        and all((step.get("action_input") or {}).get(k) == v for k, v in row["recommended"]["arguments"].items())
        for row in recommendations
    )
    return {"status": decision, "accepted": bool(answer), "predictions": (answer or {}).get("top_3_predictions", []),
            "tool_calls": tools.calls, "model_calls": len(model.records),
            "known_tokens": sum((item.get("usage") or {}).get("total_tokens", 0) for item in model.records),
            "unknown_usage_requests": sum(item.get("usage") is None for item in model.records),
            "check_suggestions": len(recommendations), "followed_exactly": followed,
            "evidence_highlight_rounds": sum(bool(row["warnings"]) for row in advice)}


def main():
    args_parser = argparse.ArgumentParser()
    args_parser.add_argument("--source", required=True, type=Path)
    args = args_parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    from evaluation import prediction_scores
    from runtime.skills import SymptomDagRegistry

    out = HERE / "results"
    out.mkdir(exist_ok=False)
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")
    inputs = [HERE / name for name in ("advisor.py", "run_pairs.py", "验证协议.md")]
    save(out / "plan.json", {"cases": list(CASES), "tool_limit": DEFAULT_TOOL_LIMIT, "model_limit": DEFAULT_MODEL_LIMIT,
                            "source": str(source), "files": {str(p): sha(p.read_bytes()) for p in inputs}})

    def paired(key):
        arms = (False, True) if key == CASES[0] else (True, False)
        for enabled in arms:
            arm = "cdea" if enabled else "native"
            folder = out / key.replace("/", "_") / arm
            try:
                result = dispatch(source, key, enabled, folder, skills)
            except Exception as exc:
                failed_result(key, arm, folder, type(exc).__name__)
                print(json.dumps({"case": key, "arm": arm, "status": "run_failure"}), flush=True)
                continue
            save(folder / "result.json", result)
            print(json.dumps({"case": key, "arm": arm, "status": result["status"],
                              "tools": result["tool_calls"]}), flush=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(paired, CASES))
    rows = []
    for case in CASES:
        label = load(source / "benchmark" / case / "metadata.json")["result"]
        group = {}
        for arm in ("native", "cdea"):
            result = load(out / case.replace("/", "_") / arm / "result.json")
            group[arm] = result | {"scores": prediction_scores(result["predictions"], label)}
        rows.append({"case": case, "label": label, **group})
    save(out / "summary.json", {"pairs": rows})
    print(json.dumps([{k: row[k] for k in ("case",)} | {
        arm: {"JRA": row[arm]["scores"]["JRA"], "tools": row[arm]["tool_calls"]} for arm in ("native", "cdea")
    } for row in rows]))


if __name__ == "__main__":
    main()
