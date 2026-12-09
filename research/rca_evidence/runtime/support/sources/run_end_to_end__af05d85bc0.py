"""Run one preregistered cold-start case through the native loop."""

import argparse
import json
import os
import sys
from pathlib import Path

import httpx
from openai import APIConnectionError, APIStatusError, OpenAI

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path[:0] = [str(PARENT), str(PARENT / "集成预实验"), str(PARENT / "证据摘要回归预实验"),
                str(PARENT / "真实LLM停止预实验"), str(PARENT / "真实LLM预实验")]

from run_pilot import Snapshot, record_decision, require, sha
from run_stopping import BASE, CREDENTIAL, ENDPOINT, MODEL, PROXY, TEMPERATURE, TIMEOUT, encode, load, save

CASES = {"selector": ("boutique/service/51", "accept", "service_selector_mismatch"),
         "competing": ("boutique/admission/12", "abstain", None)}
MODEL_LIMIT = 14


def as_action(name, data):
    return f"Action: {name}\nAction Input: {encode(data)}"


class PilotModel:
    def __init__(self, controller, client=None):
        self.controller = controller
        self.client = client
        self.records = []
        self.after_terminal = 0

    def generate(self, prompt):
        if self.controller.terminal:
            self.after_terminal += 1
            raise ValueError("Attempted to call the model after the terminal")
        if len(self.records) >= MODEL_LIMIT:
            raise ValueError("Model budget exceeded")
        record = {"prompt": prompt, "scope": "investigate" if self.controller.offers else "diagnose",
                  "fixture": self.client is None}
        self.records.append(record)
        if self.client is None:
            data = self.local_fixture()
        else:
            try:
                result = self.client.chat.completions.create(
                    model=MODEL, messages=[{"role": "user", "content": prompt}],
                    temperature=TEMPERATURE, max_completion_tokens=320 if self.controller.offers else 550,
                    extra_body={"enable_thinking": False}, response_format={"type": "json_object"},
                )
            except APIStatusError as error:
                record.update(status="api_rejected", http_status=error.status_code)
                return {"text": as_action("PilotFailure", {"reason": "api_rejected"})}
            except APIConnectionError as error:
                record.update(status="unknown_dispatch", cause=type(error.__cause__).__name__)
                return {"text": as_action("PilotFailure", {"reason": "unknown_dispatch"})}
            choice = result.choices[0] if result.choices else None
            raw = choice.message.content if choice else None
            record.update(status="received", model=result.model, response_id=result.id,
                          finish_reason=choice.finish_reason if choice else None, text=raw,
                          usage=result.usage.model_dump(mode="json") if result.usage else None)
            try:
                data = json.loads(raw) if choice and choice.finish_reason == "stop" else None
            except (json.JSONDecodeError, TypeError):
                data = None
        if not isinstance(data, dict):
            return {"text": as_action("PilotMalformed", {})}
        record["parsed"] = data
        if self.controller.offers:
            name = "PilotInvestigate" if data.get("action") == "investigate" and isinstance(data.get("question"), str) else "PilotMalformed"
        else:
            name = "PilotProposal"
        usage = record.get("usage") or {}
        return {"text": as_action(name, data), "input_tokens": usage.get("prompt_tokens"),
                "output_tokens": usage.get("completion_tokens")}

    def local_fixture(self):
        if self.controller.offers:
            return {"action": "investigate", "question": next(iter(self.controller.offers)), "reason": "Local smoke fixture."}
        case = self.controller.final_case
        if not case:
            return {"action": "abstain", "reason": "Local smoke fixture."}
        ids = [c["id"] for c in sorted(case["candidates"], key=lambda c: (not c["local"], not c["association"]))]
        return {"action": "submit", "ranked_ids": ids, "evidence_refs": list(case["observations"]),
                "reason": "Local smoke fixture."}


class TraceCapture:
    def __init__(self, controller):
        self.controller = controller
        self.saved = []

    def save_case_state(self, state):
        decision = self.controller.terminal or ("max_steps" if state.stop_reason == "max_steps" else "continue")
        self.saved.append({"step": state.current_step, "status": decision, "had_final": bool(state.final_answer)})


def client():
    key = os.environ.get(CREDENTIAL)
    require(key, f"{CREDENTIAL} is unavailable")

    def pin(request):
        require(request.method == "POST" and str(request.url) == ENDPOINT, "Unexpected inference destination")

    transport = httpx.HTTPTransport(proxy=PROXY, verify=True, trust_env=False, retries=0)
    http = httpx.Client(transport=transport, timeout=TIMEOUT, trust_env=False, follow_redirects=False,
                        event_hooks={"request": [pin]})
    return OpenAI(api_key=key, base_url=BASE, http_client=http, timeout=TIMEOUT, max_retries=0)


def run(source, test, mode, directory):
    from controller import ToolBridge
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from harness.harness import CloudOpsHarness
    from live_control import LiveControl, TOOL_LIMIT
    from runtime.core import CaseState, OutputParser

    case_id, expected, mechanism = CASES[test]
    snapshot = Snapshot(source, case_id)
    control = LiveControl(snapshot.public)
    require(not (control.task or control.workload or control.links or control.endpoints), "Preloaded diagnosis state")
    sdk = client() if mode == "live" else None
    model = PilotModel(control, sdk)
    tools = ToolBridge(snapshot.registry, control)
    capture = TraceCapture(control)
    state = CaseState(test, "boutique", snapshot.public["query"], max_steps=MODEL_LIMIT,
                      metadata={"namespace": snapshot.namespace})
    try:
        CloudOpsHarness(control, model, OutputParser(), tools, capture, None, hooks=control).run_case(state)
    finally:
        if sdk is not None:
            sdk.close()
        save(directory / "model_rounds.json", model.records)
        save(directory / "controller_events.json", control.timeline)
    status = control.terminal or "max_steps"
    payload = json.loads(state.final_answer) if status == "accept" else None
    latest = state.to_dict()
    for step in latest["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    latest.update(model_fixture=mode == "local", proposed_diagnosis=control.draft, decision_journal=capture.saved,
                  final_evidence=control.final_case["observations"] if control.final_case else None)
    kwargs = {"accepted_payload": payload, "validate_submit": OutputParser.validate_submit_payload} if payload else {}
    trace = record_decision(latest, "abstain" if status == "run_failure" else status, **kwargs)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    trace_path = directory / "trace.json"
    save(trace_path, trace)
    read, answer_source = extract_final_answer_payload(read_agent_case_for_evaluation(trace_path))
    top = read["top_3_predictions"][0] if read else None
    events = control.timeline
    tools_before_final = [event for event in events if event.get("executed_tool")]
    final_index = next((i for i, item in enumerate(events) if item["decision"] not in ("continue",)), len(events))
    checked = {
        "started_without_preloaded_target": bool(events and events[0].get("role") == "services"),
        "actual_tools_scoped_and_bounded": 0 < len(tools.calls) <= TOOL_LIMIT and
            len(tools.calls) == len(tools_before_final) and all(
                event.get("arguments", {}).get("namespace", snapshot.namespace) == snapshot.namespace
                for event in tools_before_final),
        "target_learned_from_own_tool_results": bool(control.workload and control.workload in control.links),
        "expected_terminal": status == expected,
        "official_reader_matches_terminal": bool(read) == (expected == "accept"),
        "official_top_matches_expected": (top["root_cause"] if top else None) == mechanism,
        "verified_summary_or_blocked_competition": (
            bool(top and "[E1]" in read["key_evidence_summary"] and "[E3]" in read["key_evidence_summary"])
            if expected == "accept" else bool(events and events[-1].get("reason") == "unresolved_scope_competition")),
        "no_model_or_tool_calls_after_terminal": (model.after_terminal == tools.calls_after_terminal == 0
                                                 and final_index == len(events) - 1),
    }
    real_records = [item for item in model.records if "response_id" in item]
    if mode == "live":
        checked["actual_llm_used"] = len(real_records) == len(model.records) > 0
    totals = {"case": case_id, "model_fixture": mode == "local", "decision": status,
              "terminal_reason": events[-1].get("reason") if events else None,
              "actual_model_requests": len(real_records),
              "known_model_tokens": sum((item.get("usage") or {}).get("total_tokens", 0) for item in real_records),
              "actual_tool_calls": len(tools.calls), "queries": tools.calls, "selected_workload": control.workload,
              "candidate_revision_used": bool(control.review_feedback), "official_read": bool(read),
              "official_answer_source": answer_source, "official_top": top, "checks": checked}
    save(directory / "result.json", totals)
    print(json.dumps({key: totals[key] for key in ("case", "decision", "actual_model_requests", "actual_tool_calls",
                                                   "known_model_tokens", "candidate_revision_used", "checks")}))
    return 0 if all(checked.values()) else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--mode", choices=("local", "live"), default="live")
    parser.add_argument("--run-id", default="initial")
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents/cloudops_skill_agent"))
    require(args.run_id.isascii() and args.run_id.replace("-", "").isalnum(), "Invalid run ID")
    directory = HERE / "results" / args.mode / args.run_id / args.case
    directory.mkdir(parents=True, exist_ok=False)
    files = [HERE / name for name in ("run_end_to_end.py", "live_control.py", "实验协议.md")]
    files += [PARENT / "研究方案v2.5_强基线与证据摘要修订.md", PARENT / "run_pilot.py",
              PARENT / "集成预实验/controller.py", PARENT / "证据摘要回归预实验/run_summary_regression.py",
              PARENT / "真实LLM停止预实验/run_stopping.py",
              source / "agents/cloudops_skill_agent/harness/harness.py",
              source / "agents/cloudops_skill_agent/runtime/core.py"]
    save(directory / "manifest.json", {"source": str(source), "mode": args.mode,
         "sha256": {str(path): sha(path.read_bytes()) for path in files}})
    return run(source, args.case, args.mode, directory)


if __name__ == "__main__":
    sys.exit(main())
