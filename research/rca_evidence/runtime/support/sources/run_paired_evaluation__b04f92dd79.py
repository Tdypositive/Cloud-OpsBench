"""Evaluate paired cold starts, then score from a separate label manifest."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import sys
from pathlib import Path

from openai import APIConnectionError, APIStatusError

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path[:0] = [str(PARENT), str(PARENT / "端到端诊断预实验"), str(PARENT / "集成预实验"),
                str(PARENT / "证据摘要回归预实验"), str(PARENT / "真实LLM停止预实验"),
                str(PARENT / "真实LLM预实验")]

from run_end_to_end import TraceCapture, as_action, client
from run_pilot import Snapshot, record_decision, require, sha
from run_stopping import MODEL, TEMPERATURE, convert_payload, load, save

MODEL_LIMIT = 14
TOOL_LIMIT = 11
MAX_OUTPUT_TOKENS = 550
ARMS = ("native_skill", "v25")
SEED = "v2.5-paired-2026-11-30-R1"
EXCLUDED = {"boutique/service/50", "boutique/service/51", "boutique/admission/4", "boutique/admission/12",
            "boutique/admission/13", "boutique/scheduling/90"}
STRATA = [
    ("selector", "service", "service_selector_mismatch", 3),
    ("account", "admission", "missing_service_account", 3),
    ("quota", "admission", "namespace_cpu_quota_exceeded", 3),
    ("other_scheduling", "scheduling", None, 1),
    ("other_startup", "startup", None, 1),
    ("other_runtime", "runtime", None, 1),
]


def fingerprints(source):
    native = source / "agents/cloudops_skill_agent"
    files = [HERE / "run_paired_evaluation.py", HERE / "实验协议.md",
             PARENT / "研究方案v2.5_强基线与证据摘要修订.md", PARENT / "run_pilot.py",
             PARENT / "端到端诊断预实验/live_control.py", PARENT / "端到端诊断预实验/run_end_to_end.py",
             PARENT / "集成预实验/controller.py", PARENT / "证据摘要回归预实验/run_summary_regression.py",
             PARENT / "真实LLM停止预实验/run_stopping.py", PARENT / "真实LLM停止预实验/prefixes.py",
             PARENT.parent / "cloudopsbench_path_audit/audit_attribution.py",
             PARENT.parent / "cloudopsbench_path_audit/evidence_semantics.py"]
    files += [native / name for name in ("harness/context.py", "harness/harness.py", "harness/system_prompt.md",
                                          "runtime/core.py", "runtime/contracts.py", "runtime/skills.py",
                                          "tools/cloudops.py", "tools/snapshot.py", "evaluation.py")]
    files += sorted((native / "harness/skills/boutique").glob("*.yaml"))
    return {str(file): sha(file.read_bytes()) for file in files}


def prepare(source, out):
    chosen, truth, population = [], {}, {}
    for stratum, category, target, count in STRATA:
        group = []
        for metadata in (source / "benchmark/boutique" / category).glob("*/metadata.json"):
            key = f"boutique/{category}/{metadata.parent.name}"
            settled = load(metadata)["result"]
            if key in EXCLUDED or (target is not None and settled["root_cause"] != target):
                continue
            group.append((key, settled, metadata))
        population[stratum] = len(group)
        ordered = sorted(group, key=lambda row: sha((SEED + ":" + row[0]).encode()))
        require(len(ordered) >= count, f"Not enough development cases for {stratum}")
        for key, label, metadata in ordered[:count]:
            chosen.append(key)
            truth[key] = {"stratum": stratum, "result": {field: label[field] for field in ("fault_object", "root_cause")},
                          "metadata_hash": sha(metadata.read_bytes())}
    order = sorted(chosen, key=lambda key: sha((SEED + ":order:" + key).encode()))
    records = [{"id": key, "arms": list(reversed(ARMS)) if i % 2 else list(ARMS)}
               for i, key in enumerate(order)]
    save(out / "offline_labels.json", {"selection_seed": SEED, "eligible_by_stratum": population, "labels": truth})
    save(out / "online_plan.json", {"source": str(source), "files": fingerprints(source), "cases": records,
                                   "model": MODEL, "temperature": TEMPERATURE, "thinking": False,
                                   "model_limit": MODEL_LIMIT, "tool_limit": TOOL_LIMIT,
                                   "max_output_tokens": MAX_OUTPUT_TOKENS, "retries": 0})
    print(json.dumps({"cases": len(records), "paired_runs": len(records) * len(ARMS),
                      "selected_by_stratum": {row[0]: row[3] for row in STRATA}}, ensure_ascii=False), flush=True)


class NativeBudget:
    def __init__(self, executor, state):
        self.executor = executor
        self.state = state
        self.calls = []

    def execute(self, tool, arguments):
        if len(self.calls) >= TOOL_LIMIT:
            self.state.finished = True
            self.state.stop_reason = "max_steps"
            return {"success": False, "observation": None, "error": "Tool budget exhausted", "latency": None}
        receipt = self.executor.execute(tool, arguments)
        self.calls.append({"tool": tool, "arguments": arguments, "error": receipt.get("error")})
        return receipt


class Model:
    def __init__(self, sdk, state, journal, control=None):
        self.sdk, self.state, self.control = sdk, state, control
        self.journal = journal
        self.records = []

    def append(self, data):
        with self.journal.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(data, ensure_ascii=False) + "\n")
        self.records.append(data)

    def generate(self, prompt):
        require(len(self.records) < MODEL_LIMIT, "Model budget exhausted")
        parameters = dict(model=MODEL, messages=[{"role": "user", "content": prompt}],
                          temperature=TEMPERATURE, max_completion_tokens=MAX_OUTPUT_TOKENS,
                          extra_body={"enable_thinking": False})
        if self.control:
            parameters["response_format"] = {"type": "json_object"}
        data = {"round": len(self.records) + 1, "prompt_sha256": sha(prompt.encode())}
        try:
            response = self.sdk.chat.completions.create(**parameters)
        except APIStatusError as exc:
            data.update(status="api_rejected", http_status=exc.status_code)
        except APIConnectionError as exc:
            data.update(status="unknown_dispatch", cause=type(exc.__cause__).__name__)
        except Exception as exc:
            data.update(status="run_failure", error_type=type(exc).__name__)
        else:
            choice = response.choices[0] if response.choices else None
            text = choice.message.content if choice else None
            usage = response.usage.model_dump(mode="json") if response.usage else None
            data.update(status="received", text=text, response_id=response.id, usage=usage, model=response.model,
                        finish_reason=choice.finish_reason if choice else None)
        self.append(data)
        if data["status"] != "received":
            if self.control:
                return {"text": as_action("PilotFailure", {"reason": data["status"]})}
            self.state.finished = True
            self.state.stop_reason = "run_failure"
            return {"text": ""}
        if self.control:
            try:
                structured = json.loads(text) if data["finish_reason"] == "stop" else None
            except (TypeError, json.JSONDecodeError):
                structured = None
            if not isinstance(structured, dict):
                text = as_action("PilotMalformed", {})
            elif self.control.offers:
                legal = structured.get("action") == "investigate" and isinstance(structured.get("question"), str)
                text = as_action("PilotInvestigate" if legal else "PilotMalformed", structured)
            else:
                text = as_action("PilotProposal", structured)
        usage = data.get("usage") or {}
        return {"text": text or "", "input_tokens": usage.get("prompt_tokens"),
                "output_tokens": usage.get("completion_tokens")}


def matched_draft(control, validate):
    if not control or not control.final_case or not control.draft or control.draft["action"] != "submit":
        return None
    candidates = {candidate["id"]: candidate for candidate in control.final_case["candidates"]}
    draft = convert_payload(candidates, control.draft)
    return None if validate(draft) else draft


def run_arm(source, case_id, arm, directory, skills):
    from controller import ToolBridge
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from harness.context import ContextBuilder
    from harness.harness import CloudOpsHarness
    from live_control import LiveControl
    from runtime.contracts import build_expected_output
    from runtime.core import CaseState, OutputParser, ToolExecutor
    from tools.cloudops import render_tools_description

    directory.mkdir(parents=True, exist_ok=False)
    snap = Snapshot(source, case_id)
    question = (f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snap.public['query']}'. "
                "Diagnose the root cause of this incident.")
    state = CaseState("case", "boutique", question, max_steps=MODEL_LIMIT, metadata={"namespace": snap.namespace})
    parser = OutputParser()
    control = LiveControl(snap.public) if arm == "v25" else None

    class NativeCapture:
        def save_case_state(self, _state):
            pass

    if control:
        context, tools, saver = control, ToolBridge(snap.registry, control), TraceCapture(control)
    else:
        context = ContextBuilder.from_system_prompt(render_tools_description(snap.registry), skills,
                                                     build_expected_output("boutique"))
        tools, saver = NativeBudget(ToolExecutor(snap.registry), state), NativeCapture()
    with client() as sdk:
        model = Model(sdk, state, directory / "model.jsonl", control)
        CloudOpsHarness(context, model, parser, tools, saver, skills, hooks=control).run_case(state)
    status = ((control.terminal if control else None)
              or ("accept" if state.stop_reason == "submit" else state.stop_reason)
              or "max_steps")
    payload = json.loads(state.final_answer) if status == "accept" else None
    raw = state.to_dict()
    for step in raw["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    if control:
        raw.update(proposed_diagnosis=control.draft, controller_events=control.timeline,
                   final_evidence=control.final_case["observations"] if control.final_case else None)
    kwargs = {"accepted_payload": payload, "validate_submit": parser.validate_submit_payload} if payload else {}
    trace = record_decision(raw, "abstain" if status == "run_failure" else status, **kwargs)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    trace_path = directory / "trace.json"
    save(trace_path, trace)
    extracted, _ = extract_final_answer_payload(read_agent_case_for_evaluation(trace_path))
    require(bool(extracted) == (status == "accept"), "Official answer and runtime stop disagree")
    rounds = model.records
    result = {"case": case_id, "arm": arm, "status": status, "predictions": (extracted or {}).get("top_3_predictions", []),
              "accepted": bool(extracted), "model_calls": len(rounds), "tool_calls": len(tools.calls),
              "known_tokens": sum((row.get("usage") or {}).get("total_tokens", 0) for row in rounds),
              "unknown_usage_requests": sum(row.get("usage") is None for row in rounds),
              "matched_draft": matched_draft(control, parser.validate_submit_payload),
              "scope_competition": bool(control and control.timeline and
                                        control.timeline[-1].get("reason") == "unresolved_scope_competition")}
    require(result["model_calls"] <= MODEL_LIMIT and result["tool_calls"] <= TOOL_LIMIT, "Budget exceeded")
    save(directory / "result.json", result)
    return result


def failed_result(case_id, arm, directory, error_type):
    journal = directory / "model.jsonl"
    rows = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.exists() else []
    result = {"case": case_id, "arm": arm, "status": "run_failure", "predictions": [], "accepted": False,
              "model_calls": len(rows), "tool_calls": None, "known_tokens": sum(
                  (item.get("usage") or {}).get("total_tokens", 0) for item in rows),
              "unknown_usage_requests": sum(item.get("usage") is None for item in rows),
              "matched_draft": None, "failure_type": error_type}
    directory.mkdir(parents=True, exist_ok=True)
    save(directory / "result.json", result)
    return result


def online(source, out, workers):
    from runtime.skills import SymptomDagRegistry

    plan = load(out / "online_plan.json")
    require(plan["source"] == str(source) and plan["files"] == fingerprints(source), "Frozen run inputs changed")
    skills = SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")

    def pair(row):
        for arm in row["arms"]:
            case_id = row["id"]
            target = out / "runs" / case_id.replace("/", "_") / arm
            if (target / "result.json").is_file():
                continue
            try:
                require(not target.exists(), "An earlier dispatch exists")
                result = run_arm(source, case_id, arm, target, skills)
            except Exception as exc:
                result = failed_result(case_id, arm, target, type(exc).__name__)
            print(json.dumps({k: result[k] for k in ("case", "arm", "status", "tool_calls", "model_calls")}),
                  flush=True)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks = [pool.submit(pair, case) for case in plan["cases"]]
        for task in as_completed(tasks):
            task.result()


def summarize(rows):
    n = len(rows)
    accepted = sum(row["accepted"] for row in rows)
    jra = sum(row["scores"]["JRA"] for row in rows)
    return {"N": n, "JRA_correct": int(jra), "JRA": jra / n,
            "CA_correct": int(sum(row["scores"]["CA"] for row in rows)),
            "FA_correct": int(sum(row["scores"]["FA"] for row in rows)),
            "accepted": accepted, "coverage": accepted / n, "wrong_submissions": accepted - int(jra),
            "accuracy_when_submitted": jra / accepted if accepted else None,
            "model_calls": sum(row["model_calls"] for row in rows),
            "tool_calls": sum(row["tool_calls"] for row in rows if row["tool_calls"] is not None),
            "tool_count_missing_runs": sum(row["tool_calls"] is None for row in rows),
            "known_tokens": sum(row["known_tokens"] for row in rows),
            "unknown_usage_requests": sum(row["unknown_usage_requests"] for row in rows),
            "failure": sum(row["status"] == "run_failure" for row in rows),
            "budget_exits": sum(row["status"] == "max_steps" for row in rows)}


def score(source, out):
    from evaluation import prediction_scores

    plan, offline = (load(out / name) for name in ("online_plan.json", "offline_labels.json"))
    rows, paired, stopping = [], [], []
    for spec in plan["cases"]:
        key = spec["id"]
        review = offline["labels"][key]
        label = review["result"]
        meta = source / "benchmark" / key / "metadata.json"
        require(sha(meta.read_bytes()) == review["metadata_hash"], "Scoring labels have changed")
        arms = {}
        for arm in ARMS:
            result = load(out / "runs" / key.replace("/", "_") / arm / "result.json")
            result.update(scores=prediction_scores(result["predictions"], label), stratum=review["stratum"])
            rows.append(result)
            arms[arm] = result
        a, b = (bool(arms[arm]["scores"]["JRA"]) for arm in ARMS)
        paired.append({"case": key, "label": label, "stratum": review["stratum"],
                       "native_correct": a, "v25_correct": b, "native_status": arms["native_skill"]["status"],
                       "v25_status": arms["v25"]["status"]})
        draft = arms["v25"]["matched_draft"]
        stopping.append({"case": key, "draft_submits": bool(draft),
                         "draft_correct": bool(draft and prediction_scores(draft["top_3_predictions"], label)["JRA"]),
                         "v25_submits": arms["v25"]["accepted"], "v25_correct": b})
    totals = {arm: summarize([row for row in rows if row["arm"] == arm]) for arm in ARMS}
    strata = {group: {arm: summarize([row for row in rows if row["arm"] == arm and row["stratum"] == group])
                      for arm in ARMS} for group, *_ in STRATA}
    counts = {"both_correct": sum(x["native_correct"] and x["v25_correct"] for x in paired),
              "native_only": sum(x["native_correct"] and not x["v25_correct"] for x in paired),
              "v25_only": sum(x["v25_correct"] and not x["native_correct"] for x in paired),
              "neither": sum(not x["native_correct"] and not x["v25_correct"] for x in paired)}
    output = {"overall": totals, "strata": strata, "pair_counts": counts, "pairs": paired, "rows": rows,
              "matched_stopping": stopping, "delta_JRA": totals["v25"]["JRA"] - totals["native_skill"]["JRA"]}
    save(out / "score_summary.json", output)
    print(json.dumps({"overall": totals, "pair_counts": counts, "delta_JRA": output["delta_JRA"]}), flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    parser.add_argument("--source", required=True, type=Path)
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
