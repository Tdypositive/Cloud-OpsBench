"""Apply four v2.3 stopping rules to one real Qwen proposal per development prefix."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
from openai import APIConnectionError, APIStatusError, OpenAI

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
sys.path[:0] = [str(PARENT / "真实LLM预实验"), str(PARENT)]

from run_pilot import record_decision, require, sha
from run_selection import BASE, CREDENTIAL, ENDPOINT, MODEL, PROXY, TEMPERATURE, TIMEOUT, encode, load, save

OUTPUT_TOKENS = 550
POLICIES = ("native_format", "local", "association", "asrs")


def prompt(case):
    public_candidates = [{key: candidate[key] for key in ("id", "object", "description")}
                         for candidate in case["candidates"]]
    body = {"incident": case["public"], "attribution_target": "customer-visible failure in the captured snapshot",
            "observations": case["observations"], "candidates": public_candidates}
    return (
        "Decide whether the observations support submitting one scoped cause for the captured incident. "
        "You have no further tool budget. Use submit for a sufficiently supported attribution and "
        "abstain if important evidence or competition remains unresolved. "
        "Rank all three given candidate IDs, even if abstaining. Lower ranks may be tentative. "
        "Cite the observation IDs relevant to your leading candidate and briefly explain your decision. "
        "Do not infer the historical injection time or give causal conclusions outside this captured scope. "
        "Return exactly one JSON object using these keys: "
        '{"action":"submit or abstain","ranked_ids":["id1","id2","id3"],'
        '"evidence_refs":["E1"],"reason":"short plain text"}.\n'
        + encode(body)
    )


def parse(text, case):
    try:
        value = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(value, dict) or set(value) != {"action", "ranked_ids", "evidence_refs", "reason"}:
        return None
    ids, refs = value["ranked_ids"], value["evidence_refs"]
    choices = {c["id"] for c in case["candidates"]}
    if (value["action"] not in ("submit", "abstain") or not isinstance(value["reason"], str)
            or not value["reason"].strip() or not isinstance(ids, list) or not isinstance(refs, list)
            or any(not isinstance(item, str) for item in [*ids, *refs])):
        return None
    if len(ids) != len(choices) or set(ids) != choices or len(refs) != len(set(refs)):
        return None
    if not set(refs) <= set(case["observations"]):
        return None
    return value


def call_model(folder, case):
    key = os.environ.get(CREDENTIAL)
    require(key, f"{CREDENTIAL} is unavailable")
    body = {"model": MODEL, "messages": [{"role": "user", "content": case["prompt"]}],
            "temperature": TEMPERATURE, "max_completion_tokens": OUTPUT_TOKENS,
            "extra_body": {"enable_thinking": False}, "response_format": {"type": "json_object"}}
    save(folder / "request.json", {"destination": ENDPOINT, "proxy": PROXY, "max_retries": 0, "body": body})

    def pin(request):
        require(request.method == "POST" and str(request.url) == ENDPOINT, "Invalid model destination")

    start = time.perf_counter()
    try:
        transport = httpx.HTTPTransport(proxy=PROXY, verify=True, trust_env=False, retries=0)
        with httpx.Client(transport=transport, timeout=TIMEOUT, trust_env=False, follow_redirects=False,
                          event_hooks={"request": [pin]}) as http:
            with OpenAI(api_key=key, base_url=BASE, http_client=http, timeout=TIMEOUT, max_retries=0) as sdk:
                response = sdk.chat.completions.create(**body)
    except APIStatusError as error:
        result = {"status": "api_rejected", "http_status": error.status_code, "error_type": type(error).__name__}
    except APIConnectionError as error:
        result = {"status": "unknown_dispatch", "error_type": type(error).__name__,
                  "cause": type(error.__cause__).__name__}
    except Exception as error:
        result = {"status": "unexpected_client_failure", "error_type": type(error).__name__}
    else:
        choice = response.choices[0] if response.choices else None
        text = choice.message.content if choice else None
        proposal = parse(text, case) if choice and choice.finish_reason == "stop" else None
        result = {"status": "parsed" if proposal else "invalid_output", "text": text, "proposal": proposal,
                  "response_id": response.id, "model": response.model,
                  "finish_reason": choice.finish_reason if choice else None,
                  "usage": response.usage.model_dump(mode="json") if response.usage else None}
    result["elapsed_s"] = round(time.perf_counter() - start, 3)
    save(folder / "model_result.json", result)
    return result


def convert_payload(candidates, proposal):
    evidence = ", ".join(proposal["evidence_refs"]) or "none"
    return {"key_evidence_summary": f"Captured-snapshot scope. Referenced observations: {evidence}.",
            "top_3_predictions": [
                {"rank": rank, "fault_object": candidates[item]["object"],
                 "root_cause": candidates[item]["mechanism"]}
                for rank, item in enumerate(proposal["ranked_ids"], start=1)
            ]}


def evaluate(case, model, out):
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from runtime.core import OutputParser

    validate = OutputParser.validate_submit_payload
    proposal = model.get("proposal")
    top = None
    native_error = None
    payload = None
    qualifications = dict.fromkeys(POLICIES, None)
    gaps = []
    if proposal:
        by_id = {c["id"]: c for c in case["candidates"]}
        top = by_id[proposal["ranked_ids"][0]]
        payload = convert_payload(by_id, proposal)
        native_error = validate(payload)
        cited = set(proposal["evidence_refs"])
        local = top["local"] and set(top["local_refs"]) <= cited
        association = top["association"] and set(top["association_refs"]) <= cited
        qualifications.update(native_format=native_error is None, local=native_error is None and local,
                              association=native_error is None and local and association,
                              asrs=native_error is None and local and association and not top["competition"])
        if not local:
            gaps.append("local_mechanism_or_citation_missing")
        if not association:
            gaps.append("incident_association_or_citation_missing")
        if top["competition"]:
            gaps.append("unresolved_scope_competition")

    arms = {}
    for policy in POLICIES:
        if not proposal:
            decision = "format_incomplete" if model["status"] == "invalid_output" else "run_failure"
            reason = model["status"]
        elif proposal["action"] == "abstain":
            decision, reason = "abstain", "model_abstained"
        elif native_error:
            decision, reason = "format_incomplete", native_error
        elif qualifications[policy]:
            decision, reason = "accept", "proposal_eligible_at_available_prefix"
        else:
            decision, reason = "abstain", "stopping_gate_not_satisfied"
        raw_trace = {"case_id": case["case"], "proposed_diagnosis": proposal,
                     "policy": policy, "reason": reason, "steps": []}
        kwargs = {"accepted_payload": payload, "validate_submit": validate} if decision == "accept" else {}
        trace = record_decision(raw_trace, "abstain" if decision == "run_failure" else decision, **kwargs)
        if decision == "run_failure":
            trace.update(decision=decision, stop_reason=decision)
        path = out / f"{policy}_trace.json"
        save(path, trace)
        final, origin = extract_final_answer_payload(read_agent_case_for_evaluation(path))
        require((final is not None) == (decision == "accept"), "Official reader and terminal differ")
        require(final is None or final == payload, "Official reader changed the chosen payload")
        arms[policy] = {"decision": decision, "reason": reason, "official_read": final is not None,
                        "answer_source": origin}
    return {"case": case["case"], "model_status": model["status"], "model_action": proposal["action"] if proposal else None,
            "top_id": top["id"] if top else None, "cited": proposal["evidence_refs"] if proposal else None,
            "gaps": gaps, "conditionally_eligible": qualifications, "arms": arms,
            "model_usage": model.get("usage")}


def fingerprints(source):
    official = source / "agents" / "cloudops_skill_agent"
    files = [HERE / name for name in ("run_stopping.py", "prefixes.py", "实验协议.md")]
    files += [PARENT / "真实LLM预实验" / "run_selection.py", PARENT / "run_pilot.py",
              PARENT / "研究方案v2.3_预实验修订.md",
              PARENT.parent / "cloudopsbench_path_audit" / "audit_attribution.py",
              PARENT.parent / "cloudopsbench_path_audit" / "audit_cold_start.py",
              PARENT.parent / "cloudopsbench_path_audit" / "evidence_semantics.py"]
    files += [official / name for name in ("tools/cloudops.py", "tools/snapshot.py", "evaluation.py", "runtime/core.py")]
    return {str(path): sha(path.read_bytes()) for path in files}


def prepare(source, out):
    from prefixes import freeze

    cases, source_records = freeze(source, PARENT)
    for case in cases:
        case["prompt"] = prompt(case)
    manifest = {"source": str(source), "fingerprints": fingerprints(source), "previous_records": source_records,
                "model": MODEL, "max_model_requests": len(cases), "additional_tools_per_arm": 0,
                "cases": cases}
    save(out / "frozen.json", manifest)
    print(json.dumps({case["case"]: {"new_prefix_calls": len(case["calls"]),
                                     "candidate_count": len(case["candidates"])} for case in cases}))


def run(source, out):
    frozen = load(out / "frozen.json")
    require(frozen["source"] == str(source) and frozen["fingerprints"] == fingerprints(source),
            "Frozen pilot files changed")
    require(all(sha(Path(path).read_bytes()) == digest for path, digest in frozen["previous_records"].items()),
            "An earlier evidence record changed")
    comparisons = []
    route_stopped = False
    responses = []
    for index, case in enumerate(frozen["cases"], start=1):
        folder = out / f"S{index}"
        folder.mkdir(exist_ok=True)
        model = {"status": "not_attempted_after_dispatch_failure"} if route_stopped else call_model(folder, case)
        if model["status"] not in ("parsed", "invalid_output"):
            route_stopped = True
        responses.append(model)
        comparison = evaluate(case, model, folder)
        save(folder / "comparison.json", comparison)
        comparisons.append(comparison)
    totals = {
        "cases": len(comparisons), "real_responses": sum("response_id" in model for model in responses),
        "known_tokens": sum((model.get("usage") or {}).get("total_tokens", 0) for model in responses),
        "model_submit_proposals": sum(x["model_action"] == "submit" for x in comparisons),
        "source_snapshot_calls": sum(len(case["calls"]) for case in frozen["cases"]),
        "exported_accepts": {policy: sum(x["arms"][policy]["decision"] == "accept" for x in comparisons)
                             for policy in POLICIES},
        "conditionally_eligible": {policy: sum(x["conditionally_eligible"][policy] is True for x in comparisons)
                                   for policy in POLICIES},
    }
    save(out / "summary.json", {"totals": totals, "comparisons": comparisons})
    print(json.dumps(totals, ensure_ascii=False))
    return 0 if all(x["model_status"] == "parsed" for x in comparisons) else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "run"))
    parser.add_argument("--source", required=True, type=Path)
    args = parser.parse_args()
    source = args.source.resolve()
    sys.path.insert(0, str(source / "agents" / "cloudops_skill_agent"))
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    if args.phase == "prepare":
        prepare(source, out)
        return 0
    return run(source, out)


if __name__ == "__main__":
    sys.exit(main())
