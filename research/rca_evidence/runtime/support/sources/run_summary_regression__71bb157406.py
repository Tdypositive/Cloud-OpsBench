"""Build scoped final evidence summaries and replay the frozen v2.5 checks."""

import argparse
import copy
import ipaddress
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PARENT = HERE.parent
PREVIOUS = PARENT / "强基线与停止扩展预实验" / "results"
sys.path[:0] = [str(PARENT), str(PARENT / "真实LLM停止预实验")]

from run_pilot import MISSING_ACCOUNT, require, sha
from run_stopping import convert_payload, encode, load, parse, record_decision, save


class SummaryMismatch(ValueError):
    pass


def need(condition, reason):
    if not condition:
        raise SummaryMismatch(reason)


def text(fields, name):
    value = fields.get(name)
    need(isinstance(value, str) and value.strip(), "missing_" + name)
    return value


def observation(case, ref):
    value = case.get("observations", {}).get(ref)
    need(isinstance(value, dict), "missing_observation_" + ref)
    return value


def affected_workload(case, candidate, one, two):
    namespace = text(case["public"], "namespace")
    object_id = text(candidate, "object")
    category, _, workload = object_id.partition("/")
    need(category == "app" and workload, "workload_not_bound")
    need(text(one, "namespace") == namespace, "mechanism_namespace_mismatch")
    need(type(two.get("app_bundle_ref")) is int and two["app_bundle_ref"] > 0, "app_relation_unverified")
    need(two.get("endpoints") == "<none>", "empty_endpoints_unverified")
    return namespace, workload


def request_binding(case, workload):
    three = observation(case, "E3")
    need(text(three, "resolved_service") == workload, "request_service_mismatch")
    address = text(three, "destination")
    host, _, port = address.rpartition(":")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        raise SummaryMismatch("invalid_request_destination") from None
    need(port.isascii() and port.isdigit() and 1 <= int(port) <= 65535, "invalid_request_destination")
    need(three.get("failure") == "connection refused", "request_failure_not_bound")
    source = text(three, "source_service")
    request = text(three, "request_id")
    time = text(three, "timestamp")
    return (f"The {source} request {request} at {time} recorded a connection refusal to {address}, "
            f"mapped to Service {workload} in this snapshot [E3].")


def selector_evidence(one, two, workload):
    selector, labels = one.get("selector"), one.get("actual_labels")
    need(isinstance(selector, dict) and bool(selector) and isinstance(labels, dict), "labels_unverified")
    need(all(isinstance(k, str) and isinstance(v, str) for k, v in selector.items()), "invalid_selector")
    need(all(isinstance(k, str) and isinstance(v, str) for k, v in labels.items()), "invalid_actual_labels")
    replica, pod = text(one, "owner_from_detail"), text(one, "pod")
    need(replica.startswith(f"{workload}-") and pod.startswith(f"{replica}-"), "backend_scope_unverified")
    differences = [(key, value) for key, value in sorted(selector.items()) if labels.get(key) != value]
    need(differences, "pod_matches_selector")
    claims = [f"requires {key}={expected}, actual Pod lacks {key}" if key not in labels
              else f"requires {key}={expected}, actual Pod has {key}={labels[key]}"
              for key, expected in differences]
    replicas = text(two, "current_deployment_replicas")
    need(re.fullmatch(r"1 desired \| 1 updated \| 1 total \| 1 available(?: \| 0 unavailable)?", replicas),
         "backend_coverage_unverified")
    return (f"Pod {pod} is owned by ReplicaSet {replica}. The Service selector "
            f"{', and '.join(claims)} [E1]. The deployment reports {replicas}, and the Service endpoint row "
            "is empty [E2].")


def account_evidence(case, one, two, namespace, workload):
    replica = text(one, "bound_replicaset")
    account = text(one, "referenced_service_account")
    need(text(one, "controlled_deployment") == workload, "deployment_scope_mismatch")
    event = text(one, "matching_account_rejection")
    account_match = MISSING_ACCOUNT.search(event)
    need(re.match(r"^\s*Warning\s+FailedCreate\b", event) and account_match and account_match[1] == account
         and f"{namespace}/{account}:" in event and f'pods "{replica}-' in event,
         "account_rejection_not_bound")
    need(two.get("current_replicas") == "0 current / 1 desired", "replica_condition_unverified")
    four = observation(case, "E4")
    need(four.get("account_present_in_current_list") is False, "account_absence_in_return_unverified")
    return (f"ReplicaSet {replica}, controlled by Deployment {workload}, recorded FailedCreate because "
            f"the configured ServiceAccount {namespace}/{account} was not found [E1]. "
            f"The ReplicaSet reports 0 current / 1 desired and the Service endpoint row is empty [E2]. "
            f"The returned namespace account list does not show {account} [E4].")


def verified_summary(case, candidate, proposal):
    one, two = (observation(case, ref) for ref in ("E1", "E2"))
    namespace, workload = affected_workload(case, candidate, one, two)
    refs = {"E1", "E2", "E3"}
    mechanism = candidate["mechanism"]
    if mechanism == "service_selector_mismatch":
        local = selector_evidence(one, two, workload)
    elif mechanism == "missing_service_account":
        local = account_evidence(case, one, two, namespace, workload)
        refs.add("E4")
    else:
        raise SummaryMismatch("summary_template_unavailable")
    need(refs <= set(proposal["evidence_refs"]), "summary_references_missing")
    linked = request_binding(case, workload)
    return f"Captured snapshot in namespace {namespace}, Service {workload}. {local} {linked}"


def export(case, saved_model, variant, path):
    from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
    from runtime.core import OutputParser

    validate = OutputParser.validate_submit_payload
    original = saved_model.get("proposal")
    valid = parse(encode(original), case) if original is not None else None
    candidate_map = {candidate["id"]: candidate for candidate in case["candidates"]}
    payload = None
    if valid is None:
        decision, reason = "format_incomplete", "invalid_proposal"
    elif valid["action"] != "submit":
        decision, reason = "abstain", "model_abstained"
    else:
        top = candidate_map[valid["ranked_ids"][0]]
        cited = set(valid["evidence_refs"])
        if not (top["local"] and top["association"]
                and set(top["local_refs"] + top["association_refs"]) <= cited):
            decision, reason = "abstain", "asrs_evidence_missing"
        elif top["competition"]:
            decision, reason = "abstain", "unresolved_scope_competition"
        else:
            try:
                summary = verified_summary(case, top, valid)
            except SummaryMismatch as exc:
                decision, reason = "abstain", str(exc)
            else:
                payload = convert_payload(candidate_map, valid)
                payload["key_evidence_summary"] = summary
                reason = validate(payload) or "verified_summary_exported"
                decision = "accept" if reason == "verified_summary_exported" else "format_incomplete"
    trace = {"case_id": case["case"], "variant": variant, "proposed_diagnosis": original,
             "summary_decision_reason": reason, "steps": []}
    kwargs = {"accepted_payload": payload, "validate_submit": validate} if decision == "accept" else {}
    safe = record_decision(trace, decision, **kwargs)
    save(path, safe)
    found, answer_source = extract_final_answer_payload(read_agent_case_for_evaluation(path))
    require((found is not None) == (decision == "accept"), "Official reader inconsistency")
    require(found is None or found == payload, "Official extraction changed the verified payload")
    return {"case": case["case"], "variant": variant, "decision": decision, "reason": reason,
            "draft_preserved": safe["proposed_diagnosis"] == original, "official_read": found is not None,
            "answer_source": answer_source, "official_answer": found}


def check(result, expected_decision, expected_reason, old_payload, expected_strings):
    answer = result["official_answer"]
    summary = answer["key_evidence_summary"] if answer else ""
    expected_answer = expected_decision == "accept"
    return {
        "decision": result["decision"] == expected_decision,
        "reason": result["reason"] == expected_reason,
        "draft_preserved": result["draft_preserved"],
        "official_reader": result["official_read"] == expected_answer,
        "prior_top1_preserved": ((old_payload["top_3_predictions"][0] == answer["top_3_predictions"][0])
                                 if expected_answer and old_payload and answer else not expected_answer),
        "summary_has_expected_values": all(item in summary for item in expected_strings),
        "draft_reason_absent_from_summary": ("matching labels" not in summary and "ruling out" not in summary),
    }


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--source", type=Path, required=True)
    args = cli.parse_args()
    source = args.source.resolve()
    official = source / "agents/cloudops_skill_agent"
    sys.path.insert(0, str(official))
    old = load(PREVIOUS / "frozen.json")
    require(old["source"] == str(source), "The replay source has changed")
    require(all(sha(Path(path).read_bytes()) == digest for path, digest in old["sha256"].items()),
            "An input to the original experiment has changed")
    model_files = [PREVIOUS / f"S{i}" / "model_result.json" for i in range(1, 4)]
    trace_files = [PREVIOUS / f"S{i}" / "asrs_trace.json" for i in range(1, 4)]
    source_files = [*model_files, *trace_files, PREVIOUS / "frozen.json", PREVIOUS / "summary.json",
                    HERE / "实验协议.md", HERE / "run_summary_regression.py",
                    PARENT / "研究方案v2.5_强基线与证据摘要修订.md",
                    official / "runtime/core.py", official / "evaluation.py"]
    out = HERE / "results"
    out.mkdir(exist_ok=True)
    cases = old["stopping_cases"]
    drafts = [load(path) for path in model_files]
    earlier_answers = [load(path).get("final_answer") for path in trace_files]
    matches = copy.deepcopy(cases[0])
    matches["observations"]["E1"]["actual_labels"]["env"] = "production"
    wrong_service = copy.deepcopy(cases[0])
    wrong_service["observations"]["E3"]["resolved_service"] = "other-service"
    checks = [
        ("selector", cases[0], drafts[0], "accept", "verified_summary_exported", earlier_answers[0],
         ("namespace boutique", "Service paymentservice", "requires env=production, actual Pod lacks env",
          "10.68.148.209:50051", "[E1]", "[E2]", "[E3]")),
        ("missing_account", cases[1], drafts[1], "accept", "verified_summary_exported", earlier_answers[1],
         ("namespace boutique", "Service currencyservice", "boutique/currencyservices", "0 current / 1 desired",
          "10.68.161.153:7000", "[E1]", "[E2]", "[E3]", "[E4]")),
        ("unresolved_competition", cases[2], drafts[2], "abstain", "unresolved_scope_competition", None, ()),
        ("matching_labels_control", matches, drafts[0], "abstain", "pod_matches_selector", None, ()),
        ("wrong_service_control", wrong_service, drafts[0], "abstain", "request_service_mismatch", None, ()),
    ]
    save(out / "manifest.json", {"source": str(source),
         "source_sha256": {str(path): sha(path.read_bytes()) for path in source_files},
         "mutations": {
             "matching_labels_control": {"observation": "E1.actual_labels.env", "old": None, "new": "production"},
             "wrong_service_control": {"observation": "E3.resolved_service", "old": "paymentservice", "new": "other-service"},
         }})
    results = []
    for name, case, draft, decision, reason, old_answer, strings in checks:
        result = export(case, draft, name, out / f"{name}.json")
        result["checks"] = check(result, decision, reason, old_answer, strings)
        results.append(result)
    passed = sum(all(item["checks"].values()) for item in results)
    save(out / "summary.json", {"passed": passed, "total": len(results),
                               "new_model_calls": 0, "new_tool_calls": 0, "results": results})
    print(json.dumps({"passed": passed, "total": len(results),
                      "decisions": {item["variant"]: item["decision"] for item in results}}))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
