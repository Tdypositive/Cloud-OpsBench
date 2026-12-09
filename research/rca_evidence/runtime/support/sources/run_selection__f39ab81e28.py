"""Run one DashScope smoke test and two fixed-prefix selection comparisons."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
from openai import APIConnectionError, APIStatusError, OpenAI

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent / "集成预实验")]
from run_pilot import Snapshot, require, rows, sha

BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
ENDPOINT = BASE + "/chat/completions"
PROXY = "http://127.0.0.1:7890"
MODEL = "qwen3.8-flash"
CREDENTIAL = "DASHSCOPE_API_KEY"
TEMPERATURE = 0.6
OUTPUT_TOKENS = 192
TIMEOUT = 45
TOOL_BUDGET = 2


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2) + "\n"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    with path.open("x", encoding="utf-8") as handle:
        handle.write(encode(value))


def selection_prompt(question, criterion, facts, checks, budget):
    options = [{k: check[k] for k in ("id", "tool", "arguments", "description")} for check in checks]
    state = {"question": question, "evidence_criterion": criterion, "observed_prefix": facts,
             "candidate_actions": options, "remaining_tool_calls": budget}
    return (
        "Choose the single first read-only action most likely to resolve the specified local "
        "question using the fewest calls. Use only the fixed choices. "
        "Do not produce a diagnosis or invent tool arguments. "
        'Return exactly a JSON object {"action_id":"<one allowed ID>","reason":"<one short sentence>"}.\n'
        + encode(state)
    )


def parse_selection(reply, allowed):
    try:
        payload = json.loads(reply)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict) or set(payload) != {"action_id", "reason"}:
        return None
    identifier, reason = payload["action_id"], payload["reason"]
    if not isinstance(identifier, str) or identifier not in allowed:
        return None
    return identifier if isinstance(reason, str) and reason.strip() else None


def send_prompt(folder, prompt, allowed):
    key = os.environ.get(CREDENTIAL)
    require(key, f"{CREDENTIAL} is unavailable")
    folder.mkdir(exist_ok=True)
    body = {"model": MODEL, "messages": [{"role": "user", "content": prompt}],
            "temperature": TEMPERATURE, "max_completion_tokens": OUTPUT_TOKENS,
            "extra_body": {"enable_thinking": False}, "response_format": {"type": "json_object"}}
    save(folder / "request.json", {"destination": ENDPOINT, "proxy": PROXY, "max_retries": 0, "body": body})

    def check_destination(request):
        require(str(request.url) == ENDPOINT and request.method == "POST", "Unexpected model endpoint")

    started = time.perf_counter()
    try:
        transport = httpx.HTTPTransport(proxy=PROXY, verify=True, trust_env=False, retries=0)
        with httpx.Client(transport=transport, timeout=TIMEOUT, trust_env=False, follow_redirects=False,
                          event_hooks={"request": [check_destination]}) as http:
            with OpenAI(api_key=key, base_url=BASE, http_client=http, timeout=TIMEOUT, max_retries=0) as sdk:
                response = sdk.chat.completions.create(**body)
    except APIStatusError as error:
        result = {"status": "api_rejected", "http_status": error.status_code,
                  "error_type": type(error).__name__}
    except APIConnectionError as error:
        cause = error.__cause__
        result = {"status": "connection_not_established" if isinstance(cause, httpx.ConnectError)
                  else "unknown_dispatch", "error_type": type(error).__name__,
                  "cause": type(cause).__name__}
    except Exception as error:
        result = {"status": "unexpected_client_failure", "error_type": type(error).__name__}
    else:
        first = response.choices[0] if response.choices else None
        text = first.message.content if first else None
        selection = parse_selection(text, allowed)
        valid = first is not None and first.finish_reason == "stop" and selection is not None
        result = {
            "status": "selected" if valid else "invalid_selection",
            "model": response.model, "response_id": response.id,
            "finish_reason": first.finish_reason if first else None,
            "selection": selection if valid else None, "text": text,
            "usage": response.usage.model_dump(mode="json") if response.usage else None,
        }
    result["elapsed_s"] = round(time.perf_counter() - started, 3)
    save(folder / "model_result.json", result)
    return result


def source_fingerprints(source):
    official = source / "agents" / "cloudops_skill_agent"
    files = [HERE / name for name in ("run_selection.py", "cases.py", "实验协议.md")]
    files += [HERE.parent / name for name in ("run_pilot.py", "研究方案v2.3_预实验修订.md")]
    files += [HERE.parent / "集成预实验" / "controller.py"]
    files += [official / name for name in ("tools/cloudops.py", "tools/snapshot.py", "runtime/core.py")]
    return {str(path): sha(path.read_bytes()) for path in files}


def validate_schema(snapshot, check):
    schema = snapshot.registry[check["tool"]].args_schema
    if set(check["arguments"]) - set(schema.model_fields):
        raise ValueError(f"{snapshot.case} has a non-native argument")
    schema.model_validate(check["arguments"], strict=True)


def prepare(source, out):
    from cases import quota_case, selector_case

    cases = []
    for case_id, freeze in (("boutique/service/50", selector_case), ("boutique/admission/13", quota_case)):
        snapshot = Snapshot(source, case_id)
        case = freeze(snapshot)
        signatures = {(check["tool"], encode(check["arguments"])) for check in case["checks"]}
        require(len(signatures) == len(case["checks"]), "Equivalent signatures in frozen pool")
        for check in case["checks"]:
            validate_schema(snapshot, check)
        case["prompt"] = selection_prompt(case["question"], case["criterion"], case["facts"],
                                          case["checks"], TOOL_BUDGET)
        cases.append(case)
    frozen = {"source": str(source), "source_fingerprints": source_fingerprints(source),
              "tool_budget_per_arm": TOOL_BUDGET, "model": MODEL, "max_model_requests": 3,
              "temperature": TEMPERATURE, "thinking_enabled": False, "cases": cases}
    save(out / "frozen.json", frozen)
    print(json.dumps({case["id"]: {"prefix_calls": len(case["prefix_calls"]),
                                   "candidates": len(case["checks"])} for case in cases}))


def smoke(source, out, frozen):
    selector = frozen["cases"][0]
    snapshot = Snapshot(source, selector["id"])
    check = {"id": "A", "tool": "GetResources", "description": "Read the endpoint table.",
             "arguments": {"resource_type": "endpoints", "namespace": snapshot.namespace}}
    validate_schema(snapshot, check)
    prompt = selection_prompt("Exercise the action selection interface.", "Select the available endpoint table query.",
                              {"namespace": snapshot.namespace}, [check], 1)
    folder = out / "smoke"
    result = send_prompt(folder, prompt, {"A"})
    checks = []
    if result["status"] == "selected":
        raw = snapshot.call(check["tool"], **check["arguments"])
        item = snapshot.calls[-1]
        row = rows(raw, ["NAME", "ENDPOINTS", "AGE"]).get(selector["facts"]["workload"])
        item["excerpt"] = row
        checks.append(item)
    success = (len(checks) == 1 and checks[0]["response_status"] == "observed"
               and checks[0]["excerpt"] is not None)
    save(folder / "smoke_result.json", {"passed": success, "model_status": result["status"], "tool_calls": checks})
    print(json.dumps({"smoke_passed": success, "model_status": result["status"],
                      "http_status": result.get("http_status"), "usage": result.get("usage")}))
    return 0 if success else 1


def paired(source, out, frozen):
    from cases import cdea_first, execute_arm

    require(load(out / "smoke" / "smoke_result.json")["passed"], "The smoke test must pass first")
    budget = frozen["tool_budget_per_arm"]
    comparisons = []
    stop_model_reason = None
    for index, case in enumerate(frozen["cases"], start=1):
        folder = out / f"P{index}"
        folder.mkdir(exist_ok=True)
        if stop_model_reason:
            model = {"status": "not_attempted", "reason": stop_model_reason, "selection": None}
        else:
            model = send_prompt(folder, case["prompt"], {check["id"] for check in case["checks"]})
            if model["status"] not in ("selected", "invalid_selection"):
                stop_model_reason = model["status"]
        model_first = model.get("selection")
        method_first = cdea_first(case, budget)
        arms = {
            "llm": execute_arm(Snapshot(source, case["id"]), case, model_first, budget),
            "cdea": execute_arm(Snapshot(source, case["id"]), case, method_first, budget),
        }
        result = {"case": case["id"], "model": model, "arms": arms}
        save(folder / "comparison.json", result)
        comparisons.append(result)
    records = [load(path) for path in sorted(out.glob("*/model_result.json"))]
    totals = {
        "model_requests_with_response": sum("response_id" in record for record in records),
        "model_request_records": len(records),
        "known_tokens": sum((record.get("usage") or {}).get("total_tokens", 0) for record in records),
    }
    for arm in ("llm", "cdea"):
        results = [item["arms"][arm] for item in comparisons]
        totals[arm] = {"cases": len(results), "within_budget": sum(a["within_budget"] for a in results),
                       "first_call_decisive": sum(a["first_call_decisive"] for a in results),
                       "post_prefix_tool_calls": sum(len(a["steps"]) for a in results)}
    save(out / "summary.json", {"totals": totals, "comparisons": comparisons})
    print(json.dumps(totals, ensure_ascii=False))
    return 0 if all(item["model"]["status"] == "selected" for item in comparisons) else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "smoke", "paired"))
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents" / "cloudops_skill_agent"))
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    if args.phase == "prepare":
        prepare(source, out)
        return 0
    frozen = load(out / "frozen.json")
    require(frozen["source"] == str(source) and frozen["source_fingerprints"] == source_fingerprints(source),
            "The frozen pilot, code or tool source changed")
    if args.phase == "smoke":
        return smoke(source, out, frozen)
    return paired(source, out, frozen)


if __name__ == "__main__":
    sys.exit(main())
