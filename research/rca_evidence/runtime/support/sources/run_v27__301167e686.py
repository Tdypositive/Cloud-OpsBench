"""Run the case-neutral v2.7 controller through the native Skill Agent loop."""

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path[:0] = [str(PARENT), str(PARENT / "准确率与基线配对评估"), str(PARENT / "v2.6覆盖恢复回归"),
                str(PARENT / "端到端诊断预实验"), str(PARENT / "集成预实验"),
                str(PARENT / "证据摘要回归预实验"), str(PARENT / "真实LLM停止预实验"), str(PARENT / "真实LLM预实验")]

from run_end_to_end import TraceCapture, client
from run_paired_evaluation import Model
from run_pilot import Snapshot, record_decision, require, sha
from run_stopping import save


def diagnose(source, key, directory, fixture_factory=None):
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from harness.harness import CloudOpsHarness
    from method_v27 import MechanismControl, ScopedToolBridge
    from runtime.core import CaseState, OutputParser

    # The case key selects the frozen environment and is not passed to the controller.
    snapshot = Snapshot(source, key)
    control = MechanismControl(snapshot.public)
    require(control.workload is None and not control.links and control.pod_signals is None, "Preloaded runtime facts")
    parser, saver = OutputParser(), TraceCapture(control)
    state = CaseState("run", "boutique", snapshot.public["query"], max_steps=14, metadata={"namespace": snapshot.namespace})
    tools = ScopedToolBridge(snapshot.registry, control)
    if fixture_factory is not None:
        model = fixture_factory(control)
        CloudOpsHarness(control, model, parser, tools, saver, None, hooks=control).run_case(state)
    else:
        with client() as sdk:
            model = Model(sdk, state, directory / "model.jsonl", control)
            CloudOpsHarness(control, model, parser, tools, saver, None, hooks=control).run_case(state)
    outcome = control.terminal or state.stop_reason or "max_steps"
    payload = json.loads(state.final_answer) if outcome == "accept" else None
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    trace.update(controller_events=control.timeline, final_case=control.final_case,
                 proposed_diagnosis=control.draft, local_fixture=fixture_factory is not None)
    kwargs = {"accepted_payload": payload, "validate_submit": parser.validate_submit_payload} if payload else {}
    path = directory / "trace.json"
    record = record_decision(trace, "abstain" if outcome == "run_failure" else outcome, **kwargs)
    if outcome == "run_failure":
        record.update(decision=outcome, stop_reason=outcome)
    save(path, record)
    answer, _ = extract_final_answer_payload(read_agent_case_for_evaluation(path))
    require((answer is not None) == (outcome == "accept"), "Official reader disagrees with controller terminal")
    result = {"case": key, "decision": outcome, "top": answer["top_3_predictions"][0] if answer else None,
              "reason": control.timeline[-1].get("reason") if control.timeline else None,
              "tool_calls": len(tools.calls), "model_attempts": len(model.records),
              "raw_model_responses": sum("response_id" in item for item in model.records),
              "known_tokens": sum((item.get("usage") or {}).get("total_tokens", 0) for item in model.records),
              "terminal_frozen": bool(control.timeline and control.timeline[-1]["decision"] == outcome
                                      and not getattr(model, "after_terminal", 0) and not tools.calls_after_terminal)}
    return result, record


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--run", required=True)
    args = parser.parse_args()
    require(re.fullmatch(r"boutique/[a-z_]+/\d+", args.case), "Expected a Boutique case key")
    require(args.run.isascii() and args.run.replace("-", "").isalnum(), "Invalid run identifier")
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    folder = HERE / "results" / f"live-{args.run}" / args.case.replace("/", "_")
    folder.mkdir(parents=True, exist_ok=False)
    result, _ = diagnose(source, args.case, folder)
    save(folder / "result.json", result)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["decision"] != "run_failure" else 1


if __name__ == "__main__":
    sys.exit(main())
