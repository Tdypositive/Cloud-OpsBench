"""Compare autonomous Qwen and the verified Agent on a distinct real capture."""

from argparse import ArgumentParser
from dataclasses import asdict
import json
from pathlib import Path
import sys
from unittest.mock import patch


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "v3.1配额报障在线验收"))

import incident_quota_directional as revised
import run_quota_incident_pilot as base
import run_quota_directional as training
from run_pairs import client, load, require, save, sha


policy, kernel, quota = base.policy, base.kernel, revised.quota
core, r = kernel.core, kernel.r
CAPTURE = quota.LIVE / "runs/github-47155672059"
OUT = HERE / "results" / "quota-independent-20261207-r2"
CASES = {"i01": ("blocked", ["native", "verified"]), "i02": ("recovered", ["verified", "native"])}


def source():
    fixed, fitted = training.checked()
    with patch.object(quota, "CAPTURE", CAPTURE):
        bundles = {case: quota.inputs(phase) for case, (phase, _) in CASES.items()}
    one, two = (bundles[case] for case in CASES)
    require(one["backend"]["active_replicaset_uid"] == two["backend"]["active_replicaset_uid"],
            "Failure and recovery have different replica ownership")
    two["admission"] = one["admission"]
    prior_ids = {view["report"]["request_id"] for view in fitted.values()}
    prior_rses = {view["backend"]["active_replicaset_uid"] for view in fitted.values()}
    for view in bundles.values():
        require(view["report"]["request_id"] not in prior_ids and view["backend"]["active_replicaset_uid"] not in prior_rses,
                "A tuning incident leaked into the independent run")
        view["backend"]["observation_id"] = "backend-" + sha(view["backend"]["observation_id"].encode())[:16]
        view["backend"]["selected_deployment_uids"] = list(view["backend"]["selected_deployment_uids"])
        view.pop("competing_admission")
    paths = (Path(__file__), HERE / "预实验协议.md", *(CAPTURE / name for name in
        ("blocked-report.json", "blocked-observations.json", "recovered-report.json", "recovered-observations.json", "apiserver-audit.jsonl")))
    hashes = fixed["files"] | fixed["correction_files"] | {str(path): sha(path.read_bytes()) for path in paths}
    return bundles, hashes


def prepare():
    bundles, hashes = source()
    settings = {name: asdict(r.Settings(goal=r.INCIDENT_GOAL, acquisition="native", stopping="native")
                            if name == "native" else r.Settings(goal=r.INCIDENT_GOAL)) for name in ("native", "verified")}
    OUT.mkdir(parents=True, exist_ok=False)
    save(OUT / "plan.json", {"proposal": "v3.1", "cases": {case: arms for case, (_, arms) in CASES.items()},
                            "capture": str(CAPTURE), "settings": settings, "model": kernel.common.SETTINGS,
                            "guarded_tool_execution_in_both_arms": True, "files": hashes})
    save(OUT / "tool_views.json", bundles)
    print(json.dumps({"cases": list(CASES), "same_tools": True, "same_budgets": True}), flush=True)


def checked():
    plan = load(OUT / "plan.json")
    bundles, hashes = source()
    require(plan["files"] == hashes and plan["model"] == kernel.common.SETTINGS
            and bundles == load(OUT / "tool_views.json"), "Frozen input or model settings changed")
    require(all(plan["settings"]["native"][name] == plan["settings"]["verified"][name]
                for name in ("tools", "models", "goal", "diagnostic_tokens", "review_tokens")), "Arm budgets differ")
    return plan, bundles


def run(case, arm, view, settings, sdk):
    output = OUT / case / arm
    output.mkdir(parents=True, exist_ok=False)
    namespace = view["report"]["namespace"]
    state = core.CaseState("case", "boutique", base.QUESTION, max_steps=settings.models, metadata={"namespace": namespace})
    ledger = core.EvidenceLedger(namespace)
    parser = core.OutputParser()
    registry = policy.registry(view)
    description = core.render_tools_description(registry)
    model = core.BudgetModel(r.with_token_limit(sdk, settings.diagnostic_tokens), state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    tools = r.BudgetedTools(registry, ledger, state, settings)
    tools.guarded = True
    hooks = (r.SharedTap(ledger, tools) if arm == "native" else
             revised.DirectionalQuotaASRS(ledger, tools, agent, registry, description, settings=settings,
                                           review_model=r.ReviewView(model, sdk, settings)))
    context = policy.RequestContext(hooks, description, namespace)
    skills = core.SymptomDagRegistry({}, {})
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    result = kernel.finish(output, case, settings, state, parser, model, tools, ledger, hooks, context)
    independent = revised.exact_success(ledger) or policy.assess(ledger)
    save(output / "independent_scope.json", asdict(independent) | {"known": sorted(independent.known)})
    return result


def online():
    plan, bundles = checked()
    with client() as sdk:
        for case, order in plan["cases"].items():
            for arm in order:
                result = run(case, arm, bundles[case], r.Settings(**plan["settings"][arm]), sdk)
                print(json.dumps({"case": case, "arm": arm, "status": result["status"], "tools": result["tools"],
                                  "models": result["model_calls"]}), flush=True)


def score():
    plan, bundles = checked()
    expected = {"i01": (quota.FAULT, "supported"), "i02": (policy.NO_ATTRIBUTION, "refuted")}
    runs = {}
    for case, arms in plan["cases"].items():
        rank, proof_status = expected[case]
        view = bundles[case]
        request_id = view["report"]["request_id"]
        runs[case] = {}
        for arm in arms:
            path = OUT / case / arm
            data, proof, ledger, queries, reviews = (load(path / (key + ".json")) for key in
                                                      ("result", "independent_scope", "ledger", "queries", "reviews"))
            journal = path / "model.jsonl"
            models = [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()] if journal.is_file() else []
            require(data["settings"] == plan["settings"][arm] and len(queries) == data["tools"] and len(models) == data["model_calls"]
                    and all(row["status"] == "received" for row in models), "Tool/model accounting or transport error")
            require(all(any(row["tool"] == entry["tool"] and row["arguments"] == entry["args"]
                            and row["observation_sha256"] == entry["observation_sha256"] for entry in ledger) for row in queries),
                    "Actual query is not in the evidence ledger")
            submitted = data["predictions"][0] if data["predictions"] else None
            correct = bool(submitted and submitted["root_cause"] == rank
                           and submitted["fault_object"] == f"namespace/{view['report']['namespace']}")
            scope_ok = (proof["status"] == proof_status and proof["proof"].get("request_id", proof["proof"].get("current_request")) == request_id)
            runs[case][arm] = {"runtime": data, "outcome": "correct" if correct else "wrong" if submitted else "not_submitted",
                               "evidence_qualified_correct": correct and scope_ok, "independent_scope": proof,
                               "first_draft": reviews[0]["lead_candidate"] if reviews else submitted,
                               "auto_queries": sum(ev.get("gap_followup", {}).get("tool_calls", 0) for ev in reviews),
                               "verified_attestation": reviews[-1].get("verification") if reviews else None}
    save(OUT / "summary.json", runs)
    for case, arms in runs.items():
        print(json.dumps({"case": case, "arms": {arm: {"outcome": row["outcome"], "qualified": row["evidence_qualified_correct"],
                          "tools": row["runtime"]["tools"], "models": row["runtime"]["model_calls"],
                          "auto_queries": row["auto_queries"]} for arm, row in arms.items()}}), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[parser.parse_args().phase]()
