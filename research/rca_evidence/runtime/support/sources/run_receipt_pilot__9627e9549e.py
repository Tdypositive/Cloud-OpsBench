"""Check receipt identity on a new capture and run small, matched Qwen continuations."""

from argparse import ArgumentParser
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import receipt_gate as gate
from run_pairs import client, load, require, save, sha
from shared_gap_loop import append_observation
from tools.cloudops import SimpleTool


HERE = Path(__file__).resolve().parent
OUT = HERE / "results" / "receipt-identity-20261207"
quota, base = gate.quota, gate.independent
kernel, r, core = base.kernel, base.r, base.core
CASES = {"already_read": ["off", "on"], "can_fetch": ["on"], "cannot_fetch": ["on"], "recovered": ["on"]}
QUESTION = base.base.QUESTION


def audited_view(capture):
    """Derive read intervals from the same clock and exact identifiers as the request audit."""
    audit_path = capture / "apiserver-audit.jsonl"
    events = [json.loads(line) for line in audit_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    derived = capture.with_name(capture.name + "-audited")
    verified = {}
    for phase in ("blocked", "recovered"):
        doc = load(capture / f"{phase}-observations.json")
        found = []
        for name in ("before", "after"):
            read_id = doc[name]["_capture_audit_read_id"]
            matches = [row for row in events if row.get("stage") == "ResponseComplete" and row.get("verb") == "get"
                       and row.get("objectRef", {}).get("resource") == "endpoints"
                       and all(row["objectRef"].get(k) == doc[name]["metadata"][k] for k in ("name", "namespace"))
                       and parse_qs(urlsplit(row.get("requestURI", "")).query).get("rca_observation") == [read_id]
                       and row.get("responseStatus", {}).get("code") == 200]
            require(len(matches) == 1, "A bracketing endpoint read lacks a unique server audit receipt")
            found.append(matches[0])
        before, after = found
        verified[phase] = doc | {"before_read_started": before["requestReceivedTimestamp"], "before_read_finished": before["stageTimestamp"],
                                 "after_read_started": after["requestReceivedTimestamp"], "after_read_finished": after["stageTimestamp"],
                                 "bracketing_audit_ids": [row["auditID"] for row in found]}
    derived.mkdir(exist_ok=False)
    for phase, body in verified.items():
        save(derived / f"{phase}-observations.json", body)
        save(derived / f"{phase}-report.json", load(capture / f"{phase}-report.json"))
    (derived / audit_path.name).write_bytes(audit_path.read_bytes())
    return derived


def source(capture):
    with patch.object(quota, "CAPTURE", capture):
        blocked, recovered = quota.inputs("blocked"), quota.inputs("recovered")
    _, prior = base.checked()
    old = {record["report"]["request_id"] for record in prior.values()}
    require(blocked["report"]["request_id"] not in old and recovered["report"]["request_id"] not in old,
            "The new run repeats an earlier request")
    require(blocked["request"]["http_status"] == 503 and recovered["request"]["http_status"] == 200,
            "Capture does not contain the planned failure and recovery")
    require(blocked["backend"]["active_replicaset_uid"] == recovered["backend"]["active_replicaset_uid"],
            "The service changed active controllers between requests")
    recovered["admission"] = blocked["admission"]
    for data in (blocked, recovered):
        data["backend"]["observation_id"] = "backend-" + sha(data["backend"]["observation_id"].encode())[:16]
    return blocked, recovered


def registry(bundle, case):
    tools = gate.old_policy.registry(bundle)
    error = "Error: this archived tool view has no matching admission receipt."
    if case in {"can_fetch", "cannot_fetch"}:
        tools["ReadHistoricalDenial"] = SimpleTool("ReadHistoricalDenial", tools["ReadHistoricalDenial"].description, lambda: error)
    if case == "cannot_fetch":
        tools[quota.ATTEMPT_TOOL] = SimpleTool(quota.ATTEMPT_TOOL, tools[quota.ATTEMPT_TOOL].description,
                                              lambda name, namespace: error, quota.AttemptQuery)
    return tools


def prefix_reads(bundle, case, tools, ledger):
    names = [("ReadReport", {}), (quota.REQUEST_TOOL, {"namespace": ledger.namespace, "request_id": bundle["report"]["request_id"]})]
    if case != "recovered":
        names.append(("ReadObservedBackend", {}))
    if case in {"already_read", "recovered"}:
        names.append(("ReadHistoricalDenial", {}))
    entries = []
    for tool, args in names:
        response = tools.execute(tool, args)
        append_observation(ledger, tool, args, response["observation"], response.get("error"))
        entry = ledger.entries[-1]
        require(entry["status"] == "observed", "Fixed prefix tool did not yield real archived evidence")
        entries.append({"step": entry["step"], "tool": tool, "arguments": args, "observation": json.loads(response["observation"])})
    return entries


def checked():
    plan = load(OUT / "plan.json")
    require(all(sha(Path(path).read_bytes()) == digest for path, digest in plan["files"].items())
            and plan["model"] == kernel.common.SETTINGS, "Frozen source or model configuration changed")
    return plan, load(OUT / "tool_views.json")


def prepare(capture):
    normalized = audited_view(capture)
    blocked, recovered = source(normalized)
    OUT.mkdir(parents=True, exist_ok=False)
    paths = [Path(__file__), Path(gate.__file__), HERE / "采集协议.md", HERE / "capture_receipt_cluster.py",
             Path(quota.__file__), *(capture / name for name in ("capture_plan.json", "audit-policy.yaml", "blocked-report.json", "blocked-observations.json",
             "recovered-report.json", "recovered-observations.json", "apiserver-audit.jsonl")), *normalized.glob("*.json")]
    save(OUT / "tool_views.json", {"blocked": blocked, "recovered": recovered})
    paths.append(OUT / "tool_views.json")
    save(OUT / "plan.json", {"capture": str(capture), "proposal": "v3.1", "cases": CASES,
                            "files": {str(path.resolve()): sha(path.read_bytes()) for path in paths}, "model": kernel.common.SETTINGS,
                            "settings": asdict(r.Settings(goal=r.INCIDENT_GOAL))})


def setup(bundle, case, arm, settings):
    namespace = bundle["report"]["namespace"]
    state = core.CaseState("case", "boutique", QUESTION, max_steps=settings.models, metadata={"namespace": namespace})
    ledger = core.EvidenceLedger(namespace)
    available = registry(bundle, case)
    tools = gate.ReceiptTools(available, ledger, state, settings, reuse=arm == "on")
    prefix = prefix_reads(bundle, case, tools, ledger)
    return state, ledger, available, tools, prefix


def verify():
    plan, inputs = checked()
    settings = r.Settings(**plan["settings"])
    bundle = inputs["blocked"]
    _, ledger, _, tools, _ = setup(bundle, "already_read", "on", settings)
    args = {"name": bundle["admission"]["attempt_id"], "namespace": ledger.namespace}
    before = gate.identity_assess(ledger)
    require(before.status == "supported" and tools.calls == 4, "Known historical receipt was not verified")
    require(tools.execute(quota.ATTEMPT_TOOL, args)["success"] and tools.calls == 4 and tools.identity_reuses,
            "Equivalent request caused a repeated tool call")
    require(gate.ReceiptASRS.old_assess(ledger).status == "unresolved", "Control accidentally uses the new identity gate")
    append_observation(ledger, quota.ATTEMPT_TOOL, args, json.dumps(bundle["admission"]))
    duplicate = gate.identity_assess(ledger)
    require(duplicate.status == "supported" and len(duplicate.proof["equivalent_attempt_refs"]) == 2, "Duplicate created an artificial conflict")
    contradictory = deepcopy(bundle["admission"])
    contradictory["message"] += " contradictory source observation"
    append_observation(ledger, quota.ATTEMPT_TOOL, args, json.dumps(contradictory))
    require(gate.identity_assess(ledger).status == "competing", "Contradictory content under one ID did not fail closed")
    _, clean, _, _, _ = setup(bundle, "can_fetch", "on", settings)
    append_observation(clean, "ReadHistoricalDenial", {}, json.dumps(bundle["admission"] | {"capture": "different-window"}))
    require(gate.identity_assess(clean).status == "unresolved", "Cross-window observation was incorrectly used")
    save(OUT / "guard_results.json", {"same_receipt": before.status, "duplicate": duplicate.status, "conflict": "competing",
                                     "cross_window": "unresolved", "deduplicated_attempts": len(tools.identity_reuses), "model_calls": 0})


class Context(gate.old_policy.RequestContext):
    def __init__(self, *args, prefix):
        super().__init__(*args)
        self.prefix = prefix

    def build(self, state):
        return (super().build(state) + "\n\nPreviously executed, same-window tool observations. "
                "Cite them or obtain a missing observation; do not assume a request result from history alone.\n"
                + json.dumps(self.prefix, ensure_ascii=False))


def run(case, arm, bundle, settings, sdk):
    folder = OUT / case / arm
    folder.mkdir(parents=True, exist_ok=False)
    state, ledger, registry, tools, prefix = setup(bundle, case, arm, settings)
    parser = core.OutputParser()
    description = core.render_tools_description(registry)
    model = core.BudgetModel(r.with_token_limit(sdk, settings.diagnostic_tokens), state, folder / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    hooks = gate.ReceiptASRS(ledger, tools, agent, registry, description, reuse=arm == "on",
                            settings=settings, review_model=r.ReviewView(model, sdk, settings))
    context = Context(hooks, description, ledger.namespace, prefix=prefix)
    skills = core.SymptomDagRegistry({}, {})
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    result = kernel.finish(folder, case, settings, state, parser, model, tools, ledger, hooks, context)
    save(folder / "receipt_reuses.json", {"prefix_calls": len(prefix), "explicit_alias_reuses": tools.identity_reuses,
                                         "qualified_scope": asdict(hooks.assess_current(ledger)) | {"known": sorted(hooks.assess_current(ledger).known)}})
    return result


def online():
    plan, bundles = checked()
    require((OUT / "guard_results.json").is_file(), "Verify the identity guards before model calls")
    with client() as sdk:
        for case, order in plan["cases"].items():
            data = bundles["recovered" if case == "recovered" else "blocked"]
            for arm in order:
                result = run(case, arm, data, r.Settings(**plan["settings"]), sdk)
                print(json.dumps({"case": case, "arm": arm, "status": result["status"], "tools": result["tools"],
                                  "models": result["model_calls"]}), flush=True)


def score():
    plan, _ = checked()
    output = {}
    for case, order in plan["cases"].items():
        output[case] = {}
        for arm in order:
            folder = OUT / case / arm
            result, reviews, queries, reuse = (load(folder / f"{name}.json") for name in
                                               ("result", "reviews", "queries", "receipt_reuses"))
            replies = [json.loads(line) for line in (folder / "model.jsonl").read_text(encoding="utf-8").splitlines()]
            require(len(queries) == result["tools"] and len(replies) == result["model_calls"]
                    and all(row["status"] == "received" for row in replies), "Model or query accounting is inconsistent")
            rank = result["predictions"][0]["root_cause"] if result["predictions"] else None
            expected = gate.old_policy.NO_ATTRIBUTION if case == "recovered" else quota.FAULT
            output[case][arm] = {"submitted": rank, "expected_if_observable": expected, "status": result["status"],
                                  "correct": rank == expected and case != "cannot_fetch", "calls": len(queries),
                                  "prefix_calls": reuse["prefix_calls"], "models": len(replies),
                                  "audit_reads": sum(row["tool"] == quota.ATTEMPT_TOOL for row in queries),
                                  "auto_reads": sum(row.get("gap_followup", {}).get("tool_calls", 0) for row in reviews),
                                  "reuse_attempts": reuse["explicit_alias_reuses"], "scope": reuse["qualified_scope"]["status"]}
    save(OUT / "summary.json", output)
    print(json.dumps(output, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "verify", "online", "score"))
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    {"prepare": lambda: prepare(args.capture.resolve()), "verify": verify, "online": online, "score": score}[args.phase]()
