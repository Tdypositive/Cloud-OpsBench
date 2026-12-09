"""Run the two-case native Agent pilot with a shared online ledger."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from run_new_batch import fingerprints
from run_pairs import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, NativeCapture, NativeTools, Snapshot, client, load
from run_pairs import record_decision, require, save, sha
from budget_model import BudgetModel, MAX_OUTPUT_TOKENS, MODEL, TEMPERATURE


HERE = Path(__file__).resolve().parent
OUT = HERE / "results/shared-ledger-pilot"
CASES = ("boutique/scheduling/123", "boutique/admission/1")
ARMS = ("ledger_cdea", "ledger_cdea_asrs")


def preflight():
    from evidence_ledger import EvidenceLedger
    from ledger_review import CORDON, review

    traces = (
        "scoped-guidance-regression/run/trace.json",
        "new-public-batch/runs/boutique_admission_1/cdea/trace.json",
    )
    checks = []
    for name in traces:
        trace = load(HERE / "results" / name)
        ledger = EvidenceLedger(trace["metadata"]["namespace"])
        top = trace["steps"][-1]["action_input"]["top_3_predictions"][0]
        require(review(ledger, top).status == "unknown", "Empty ledger qualified a claim")
        for item in trace["steps"]:
            if item["action_type"] == "tool":
                ledger.append(SimpleNamespace(**item))
        assessment = review(ledger, top)
        require(assessment.status == "supported", f"Archived source binding failed: {assessment.reason}")
        if name == traces[0]:
            rival = review(ledger, top | {"root_cause": CORDON})
            require(rival.status == "competing_supported", "Scheduling restriction competition was lost")
        checks.append({"trace": name, "assessment": assessment.status, "refs": assessment.refs})
    return checks


def dispatch(source, key, arm, skills, path):
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from evidence_ledger import EvidenceLedger
    from harness.context import ContextBuilder
    from harness.harness import CloudOpsHarness
    from ledger_integration import LedgerContext, LedgerHooks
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
    base = ContextBuilder.from_system_prompt(render_tools_description(snap.registry), skills, build_expected_output("boutique"))
    ledger = EvidenceLedger(snap.namespace)
    hooks = LedgerHooks(ledger, tools, arm == "ledger_cdea_asrs")
    context = LedgerContext(base, snap.registry, tools, hooks)
    with client() as sdk:
        model = BudgetModel(sdk, state, path / "model.jsonl")
        CloudOpsHarness(context, model, parser, tools, NativeCapture(), skills, hooks=hooks).run_case(state)
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    payload = json.loads(state.final_answer) if status == "accept" else None
    args = {"accepted_payload": payload, "validate_submit": parser.validate_submit_payload} if payload else {}
    trace = record_decision(trace, "abstain" if status == "run_failure" else status, **args)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    save(path / "trace.json", trace)
    save(path / "evidence_ledger.json", {"namespace": ledger.namespace, "entries": ledger.entries})
    save(path / "advice.json", context.advisor.records)
    save(path / "submission_reviews.json", hooks.events)
    answer, _ = extract_final_answer_payload(read_agent_case_for_evaluation(path / "trace.json"))
    require(bool(answer) == (status == "accept"), "Official evaluator and runtime disagree")
    require(len(ledger.entries) <= DEFAULT_TOOL_LIMIT and len(model.records) <= DEFAULT_MODEL_LIMIT, "Budget exceeded")
    require(all(entry["step"] == step["step_id"] for entry, step in zip(
        ledger.entries, (step for step in trace["steps"] if step["action_type"] == "tool"), strict=True)),
        "Ledger and tool trace do not align")
    return {"status": status, "predictions": (answer or {}).get("top_3_predictions", []),
            "tools": tools.calls, "models": len(model.records),
            "truncations": sum(item.get("finish_reason") == "length" for item in model.records),
            "guidance_checks": sum(bool(row["recommended"]) for row in context.advisor.records),
            "review_checks": sum(bool((row.get("review_followup") or {}).get("suggested_check"))
                                 for row in context.advisor.records), "reviews": hooks.events}


def run(source):
    from evaluation import prediction_scores
    from runtime.skills import SymptomDagRegistry

    offline = preflight()
    OUT.mkdir(exist_ok=False)
    names = ("evidence_ledger.py", "ledger_review.py", "ledger_integration.py", "evidence_aware_advisor.py",
             "scoped_advisor.py", "run_ledger_pilot.py", "统一账本预实验协议.md")
    files = fingerprints(source) | {str(HERE / name): sha((HERE / name).read_bytes()) for name in names}
    for key in CASES:
        path = source / "benchmark" / key
        for name in ("metadata.json", "tool_cache.json", "raw_data/logs.json"):
            if (file := path / name).is_file():
                files[str(file)] = sha(file.read_bytes())
    save(OUT / "plan.json", {"cases": CASES, "arms": ARMS, "model": MODEL, "temperature": TEMPERATURE,
                             "output_tokens": MAX_OUTPUT_TOKENS, "tool_limit": DEFAULT_TOOL_LIMIT,
                             "model_limit": DEFAULT_MODEL_LIMIT, "thinking": False, "retries": 0,
                             "files": files, "preflight": offline})
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")

    def paired(key):
        results = {}
        arms = ARMS if key == CASES[0] else ARMS[::-1]
        for arm in arms:
            path = OUT / key.replace("/", "_") / arm
            try:
                row = dispatch(source, key, arm, skills, path)
            except Exception as exc:
                path.mkdir(parents=True, exist_ok=True)
                row = {"status": "run_failure", "error_type": type(exc).__name__, "predictions": []}
            save(path / "result.json", row)
            results[arm] = row
            print(json.dumps({"case": key, "arm": arm, "status": row["status"],
                              "tools": row.get("tools"), "models": row.get("models")}), flush=True)
        return results

    with ThreadPoolExecutor(max_workers=2) as pool:
        outputs = list(pool.map(paired, CASES))
    records = []
    for key, result in zip(CASES, outputs, strict=True):
        metadata = source / "benchmark" / key / "metadata.json"
        require(sha(metadata.read_bytes()) == files[str(metadata)], "Official result file changed during execution")
        label = load(metadata)["result"]
        for row in result.values():
            row["scores"] = prediction_scores(row["predictions"], label)
            row["initial_scores"] = prediction_scores(row["reviews"][0]["draft"]["top_3_predictions"], label) if row.get("reviews") else None
        records.append({"case": key, "label": label, "arms": result})
    save(OUT / "summary.json", {"pairs": records})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("preflight", "online"))
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    if args.phase == "preflight":
        print(json.dumps(preflight(), ensure_ascii=False))
    else:
        run(source)
