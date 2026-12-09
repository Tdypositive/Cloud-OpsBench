"""Run the budget-configurable controller against public inputs and native snapshot tools."""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path[:0] = [str(PARENT / "v2.9取证路径修复"), str(PARENT / "v2.8证据修复"), str(PARENT / "v2.7通用证据改进")]

from run_v27 import Snapshot, TraceCapture, client, record_decision, require, save, sha

DEFAULT_TOOL_LIMIT = 20
DEFAULT_MODEL_LIMIT = 30


def diagnose(source, key, directory, fixture_factory=None, incident_observation=None, *,
             tool_limit=DEFAULT_TOOL_LIMIT, model_limit=DEFAULT_MODEL_LIMIT, control_factory=None):
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from harness.harness import CloudOpsHarness
    from method_v27 import ScopedToolBridge
    from method_v210 import BudgetControl
    from runtime.core import CaseState, OutputParser
    from budget_model import BudgetModel
    from diagnosis_report import diagnosis_report

    snapshot = Snapshot(source, key)
    public = dict(snapshot.public)
    if incident_observation is not None:
        public["incident_observation"] = incident_observation
    control = (control_factory or BudgetControl)(public, tool_limit)
    parser, saver = OutputParser(), TraceCapture(control)
    state = CaseState("run", "boutique", public["query"], max_steps=model_limit,
                      metadata={"namespace": snapshot.namespace})
    tools = ScopedToolBridge(snapshot.registry, control)
    if fixture_factory is not None:
        model = fixture_factory(control)
        CloudOpsHarness(control, model, parser, tools, saver, None, hooks=control).run_case(state)
    else:
        with client() as sdk:
            model = BudgetModel(sdk, state, directory / "model.jsonl", control)
            CloudOpsHarness(control, model, parser, tools, saver, None, hooks=control).run_case(state)
    outcome = control.terminal or state.stop_reason or "max_steps"
    payload = json.loads(state.final_answer) if outcome == "accept" else None
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    trace.update(controller_events=control.timeline, final_case=control.final_case,
                 proposed_diagnosis=control.draft, local_fixture=fixture_factory is not None)
    kwargs = {"accepted_payload": payload, "validate_submit": parser.validate_submit_payload} if payload else {}
    record = record_decision(trace, "abstain" if outcome == "run_failure" else outcome, **kwargs)
    if outcome == "run_failure":
        record.update(decision=outcome, stop_reason=outcome)
    path = directory / "trace.json"
    save(path, record)
    answer, _ = extract_final_answer_payload(read_agent_case_for_evaluation(path))
    require((answer is not None) == (outcome == "accept"), "Official reader disagrees with controller terminal")
    result = {"case": key, "decision": outcome, "top": answer["top_3_predictions"][0] if answer else None,
              "diagnosis": diagnosis_report(record, answer),
              "reason": control.timeline[-1].get("reason") if control.timeline else None,
              "tool_calls": len(tools.calls), "model_attempts": len(model.records),
              "raw_model_responses": sum("response_id" in item for item in model.records),
              "tool_limit": tool_limit, "model_limit": model_limit,
              "known_tokens": sum((item.get("usage") or {}).get("total_tokens", 0) for item in model.records)}
    return result, record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--incident-observation", type=Path, help="Public external observation or attempt evidence")
    parser.add_argument("--tool-limit", type=int, default=DEFAULT_TOOL_LIMIT, help="Maximum tool calls (default: %(default)s)")
    parser.add_argument("--model-limit", type=int, default=DEFAULT_MODEL_LIMIT, help="Maximum model calls (default: %(default)s)")
    args = parser.parse_args()
    require(args.tool_limit > 0 and args.model_limit > 0, "Budgets must be positive")
    require(re.fullmatch(r"boutique/[a-z_]+/\d+", args.case), "Expected a Boutique case key")
    require(args.run.isascii() and args.run.replace("-", "").isalnum(), "Invalid run identifier")
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    incident = json.loads(args.incident_observation.read_text(encoding="utf-8")) if args.incident_observation else None
    require(incident is None or isinstance(incident, dict), "Expected an incident observation object")
    folder = HERE / "results" / f"live-{args.run}" / args.case.replace("/", "_")
    folder.mkdir(parents=True, exist_ok=False)
    result, _ = diagnose(source, args.case, folder, incident_observation=incident,
                         tool_limit=args.tool_limit, model_limit=args.model_limit)
    save(folder / "result.json", result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["decision"] != "run_failure" else 1


if __name__ == "__main__":
    sys.exit(main())
