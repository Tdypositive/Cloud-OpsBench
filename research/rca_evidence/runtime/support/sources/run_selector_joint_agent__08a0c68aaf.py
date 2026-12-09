"""Run the numbered Agent with JSON review, selector verification and joint stopping."""

import argparse
import json
from pathlib import Path
import re
import sys

from run_pairs import NativeCapture, Snapshot, client, record_decision, require, save, sha
from run_ledger_pilot import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT
from budget_model import BudgetModel


def dispatch(source, case, folder, *, symmetric=False):
    from claim_integration import AgentModel, ClaimContext, SnapshotTools
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from evidence_ledger import EvidenceLedger
    from harness.context import ContextBuilder
    from harness.harness import CloudOpsHarness
    from runtime.contracts import build_expected_output
    from runtime.core import CaseState, OutputParser, ToolExecutor
    from runtime.skills import SymptomDagRegistry
    from selector_joint_policy import SelectorJointReviewHooks
    from structured_review_model import structured_review_view
    from symmetric_placement_review import SymmetricPlacementReviewHooks
    from tools.cloudops import render_tools_description

    snapshot = Snapshot(source, case)
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")
    question = (f"The Kubernetes environment in namespace {snapshot.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snapshot.public['query']}'. "
                "Diagnose the root cause of this incident.")
    state = CaseState("case", "boutique", question, max_steps=DEFAULT_MODEL_LIMIT, metadata={"namespace": snapshot.namespace})
    parser = OutputParser()
    description = render_tools_description(snapshot.registry)
    base = ContextBuilder.from_system_prompt(description, skills, build_expected_output("boutique"))
    ledger = EvidenceLedger(snapshot.namespace)
    tools = SnapshotTools(ToolExecutor(snapshot.registry), state, ledger, snapshot.registry)

    folder.mkdir(parents=True, exist_ok=False)
    with client() as sdk:
        model = BudgetModel(sdk, state, folder / "model.jsonl")
        agent = AgentModel(model, state)
        hook_type = SymmetricPlacementReviewHooks if symmetric else SelectorJointReviewHooks
        hooks = hook_type(ledger, tools, agent, snapshot.registry, description, review_model=structured_review_view(model))
        context = ClaimContext(base, snapshot.registry, tools, hooks)
        CloudOpsHarness(context, agent, parser, tools, NativeCapture(), skills, hooks=hooks).run_case(state)

    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    args = {"accepted_payload": json.loads(state.final_answer), "validate_submit": parser.validate_submit_payload} if status == "accept" else {}
    trace = record_decision(trace, "abstain" if status == "run_failure" else status, **args)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    save(folder / "trace.json", trace)
    save(folder / "evidence_ledger.json", {"namespace": ledger.namespace, "entries": ledger.entries})
    save(folder / "advice.json", context.advisor.records)
    save(folder / "submission_reviews.json", hooks.events)
    answer, _ = extract_final_answer_payload(read_agent_case_for_evaluation(folder / "trace.json"))
    require(bool(answer) == (status == "accept"), "Final status differs from the official evaluator")
    require(tools.calls <= DEFAULT_TOOL_LIMIT and len(model.records) <= DEFAULT_MODEL_LIMIT, "Budget exceeded")
    last = hooks.events[-1] if hooks.events else {}
    result = {"case": case, "status": status, "predictions": (answer or {}).get("top_3_predictions", []),
              "symmetric_scope_review": symmetric,
              "tools": tools.calls, "models": len(model.records), "joint_diagnosis": last.get("joint_diagnosis"),
              "terminal_reason": last.get("terminal_reason"), "reviews": hooks.events}
    save(folder / "result.json", result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--run", required=True)
    parser.add_argument("--symmetric", action="store_true", help="Check eligible placement disagreements symmetrically")
    args = parser.parse_args()
    require(re.fullmatch(r"boutique/[a-z_]+/\d+", args.case), "Expected a Boutique case")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.run), "Expected a unique run identifier")
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    folder = Path(__file__).resolve().parent / "results" / f"selector-joint-{args.run}" / args.case.replace("/", "_")
    row = dispatch(source, args.case, folder, symmetric=args.symmetric)
    print(json.dumps({key: row[key] for key in ("case", "status", "tools", "models", "terminal_reason")}, ensure_ascii=False))
