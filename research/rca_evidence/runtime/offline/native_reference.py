"""Unmodified official Skill Agent reference on the frozen development cases.

The native harness has a single iteration cap, unlike the research harness's
separate tool and model budgets. Use min(tools, models) to respect both upper
bounds and report that difference. No ASRS/CDEA hooks are installed.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from run_development import ROOT, METRICS, case_path, read, revision, verify_plan, write, mean


def load_native(root):
    native = root / "agents" / "cloudops_skill_agent"
    sys.path.insert(0, str(native))
    spec = importlib.util.spec_from_file_location("official_native_reference_run", native / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def iteration_cap(plan):
    return min(plan["settings"]["tools"], plan["settings"]["models"])


def native_case_config(root, plan, output, case, endpoint="", secret=""):
    _, category, name = case.split("/")
    model = {"model": plan["model"], "provider": "openai_compatible",
             "api_base": endpoint, "api_key": secret, "temperature": plan["temperature"],
             "max_tokens": plan["settings"]["diagnostic_tokens"], "timeout": 60}
    if plan["qwen"]:
        model["enable_thinking"] = False
    return {"model": model, "diagnosis": {"system": "boutique", "fault_category": category,
            "case_name": name, "dataset_root": str(root), "save_root": str(output),
            "max_iterations": iteration_cap(plan)}}


def native_trace_path(output, plan, case):
    system, category, name = case.split("/")
    return output / system / plan["model"] / category / name / (name + ".json")


def reference_plan(plan):
    return {"scope": "official_skill_agent_external_reference_not_factorial_arm",
            "native_iteration_cap": iteration_cap(plan),
            "research_tools_cap": plan["settings"]["tools"], "research_models_cap": plan["settings"]["models"],
            "maximum_native_steps_and_model_calls": len(plan["assignments"]) * iteration_cap(plan),
            "same_separate_budget_enforcement": False, "sdk_retries": 0}


def run_reference(root, plan, output, api_base=None):
    from adapters import model_configuration
    verify_plan(root, plan, revision(ROOT))
    endpoint, secret = model_configuration(SimpleNamespace(api_base=api_base, model=plan["model"]))
    # The official runner uses model ID as a path component.
    if Path(plan["model"]).is_absolute() or ".." in Path(plan["model"]).parts:
        raise ValueError("Unsafe native model identifier path")
    native = load_native(root)
    registry = native.SymptomDagRegistry.load(
        root / "agents/cloudops_skill_agent/harness/skills/boutique", expected_system="boutique")
    first = native_case_config(root, plan, output, plan["assignments"][0]["case"], endpoint, secret)
    runner = native.build_model_runner(first["model"])
    # Preserve the official request and harness; disable hidden SDK retries.
    runner.client = runner.client.with_options(max_retries=0)
    output.mkdir(parents=True, exist_ok=False)
    write(output / "plan.json", plan)
    write(output / "reference_protocol.json", reference_plan(plan))
    errors = []
    try:
        for item in plan["assignments"]:
            case = item["case"]
            config = native_case_config(root, plan, output, case, endpoint, secret)
            try:
                native.run_case(config, case_path(root, case), runner, registry)
            except Exception as exc:
                errors.append({"case": case, "error": type(exc).__name__})
    finally:
        runner.client.close()
        write(output / "run_errors.json", errors)


def score_reference(root, output):
    plan = read(output / "plan.json")
    verify_plan(root, plan, revision(ROOT))
    native = load_native(root)
    from evaluation import evaluate_case
    rows, missing = [], []
    for item in plan["assignments"]:
        case = item["case"]
        _, category, name = case.split("/")
        trace = native_trace_path(output, plan, case)
        labels = root / "process-label/boutique" / category
        if not trace.is_file() or not (labels / name / "milestone.json").is_file():
            missing.append(case)
            continue
        state = read(trace)
        if len(state["steps"]) > iteration_cap(plan):
            raise ValueError("Native reference exceeded declared iteration cap")
        detail = evaluate_case(name, labels, trace.parent.parent)
        rows.append({"case": case, "metrics": detail["metrics"], "stop_reason": state.get("stop_reason"),
                     "native_steps": len(state["steps"]), "native_tool_steps": sum(s.get("action_type") == "tool" for s in state["steps"])})
    return {"scope": "official_native_trace_reference_not_factorial_effect",
            "protocol": reference_plan(plan), "rows": rows, "missing": missing,
            "mean_scored_metrics": {m: mean([r["metrics"][m] for r in rows]) for m in METRICS},
            "planned_jra_lower_bound": sum(r["metrics"]["JRA"] for r in rows) / len(plan["assignments"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("--plan", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--api-base")
    score = commands.add_parser("score")
    score.add_argument("--output", type=Path, required=True)
    score.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "run":
        run_reference(args.data_root.resolve(), read(args.plan), args.output, args.api_base)
    else:
        result = score_reference(args.data_root.resolve(), args.output)
        write(args.out, result)
        print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
