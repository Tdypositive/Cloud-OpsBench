"""Use real Qwen to assess two exact requests against the same earlier quota denial."""

from argparse import ArgumentParser
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path

import incident_quota_online as policy
from run_pairs import client, load, require, save, sha


HERE = Path(__file__).resolve().parent
EARLIER = HERE.parent / "v3.1补查闭环跨机制预实验/results/cross-mechanism-20261207"
OUT = HERE / "results" / "quota-incident-live-20261207"
CASES = {"r01": "quota_blocked", "r02": "quota_recovered"}
kernel = policy.scheduler.kernel
core, r = kernel.core, kernel.r
QUESTION = ("A frontend interaction was reported for the captured window. An older Pod quota denial is known. "
            "Determine whether the namespace Pod quota caused this exact reported request to fail. "
            "Use the independently reported identifier and distinguish the current response from history.")


def source():
    result = load(EARLIER / "results.json")
    require(all(sha(Path(path).read_bytes()) == expected for path, expected in result["files"].items()), "Cross-mechanism inputs changed")
    views = load(EARLIER / "real_receipts.json")
    bundles = {case: deepcopy(views[name]) for case, name in CASES.items()}
    for case, view in bundles.items():
        digest = sha(view["backend"]["observation_id"].encode())
        view["backend"]["observation_id"] = "backend-" + digest[:16]
        # Model evidence contains identities and observed tool results. Experiment phase and offline classifications stay outside the tools.
        view.pop("competing_admission")
        require(view["report"]["request_id"] == view["request"]["request_id"], "Mismatched real request")
    require(bundles["r01"]["admission"] == bundles["r02"]["admission"], "Historical denial differs across windows")
    files = (Path(__file__), Path(policy.__file__), HERE / "预实验协议.md", EARLIER / "real_receipts.json", EARLIER / "results.json")
    hashes = result["files"] | {str(path): sha(path.read_bytes()) for path in files}
    return bundles, hashes


def prepare():
    bundles, hashes = source()
    settings = r.Settings(goal=r.INCIDENT_GOAL)
    OUT.mkdir(parents=True, exist_ok=False)
    save(OUT / "plan.json", {"proposal": "v3.1", "cases": list(CASES), "settings": asdict(settings),
                            "model": kernel.common.SETTINGS, "files": hashes, "case_identifiers_hidden": True})
    save(OUT / "tool_views.json", bundles)
    print(json.dumps({"cases": list(CASES), "settings": asdict(settings)}), flush=True)


def checked():
    plan = load(OUT / "plan.json")
    bundles, hashes = source()
    require(plan["files"] == hashes and plan["model"] == kernel.common.SETTINGS
            and bundles == load(OUT / "tool_views.json"), "Frozen data or model settings changed")
    return plan, bundles


def dispatch(case, bundle, settings, sdk):
    output = OUT / case
    output.mkdir(exist_ok=False)
    namespace = bundle["report"]["namespace"]
    state = core.CaseState("case", "boutique", QUESTION, max_steps=settings.models, metadata={"namespace": namespace})
    ledger = core.EvidenceLedger(namespace)
    parser = core.OutputParser()
    available = policy.registry(bundle)
    description = core.render_tools_description(available)
    model = core.BudgetModel(r.with_token_limit(sdk, settings.diagnostic_tokens), state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    tools = r.BudgetedTools(available, ledger, state, settings)
    hooks = policy.IncidentQuotaASRS(ledger, tools, agent, available, description, settings=settings, review_model=r.ReviewView(model, sdk, settings))
    context = policy.RequestContext(hooks, description, namespace)
    skills = core.SymptomDagRegistry({}, {})
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    return kernel.finish(output, case, settings, state, parser, model, tools, ledger, hooks, context)


def online():
    plan, bundles = checked()
    with client() as sdk:
        for case in plan["cases"]:
            outcome = dispatch(case, bundles[case], r.Settings(**plan["settings"]), sdk)
            print(json.dumps({"case": case, "status": outcome["status"], "tools": outcome["tools"],
                              "models": outcome["model_calls"]}), flush=True)


def score():
    plan, bundles = checked()
    expected = {"r01": policy.quota.FAULT, "r02": policy.NO_ATTRIBUTION}
    runs = {}
    for case in plan["cases"]:
        folder = OUT / case
        data, reviews, queries, ledger = (load(folder / (key + ".json")) for key in ("result", "reviews", "queries", "ledger"))
        models = [json.loads(line) for line in (folder / "model.jsonl").read_text(encoding="utf-8").splitlines()]
        require(data["settings"] == plan["settings"] and len(queries) == data["tools"] and len(models) == data["model_calls"]
                and all(row["status"] == "received" for row in models), "Budget or model transport mismatch")
        require(all(any(item["tool"] == row["tool"] and item["args"] == row["arguments"]
                        and item["observation_sha256"] == row["observation_sha256"] for item in ledger) for row in queries),
                "A query is missing from the ledger")
        submitted = data["predictions"][0] if data["predictions"] else None
        actual_request = bundles[case]["report"]["request_id"]
        matched = (reviews[-1].get("scope_finding", {}).get("details", {}) if reviews else {})
        if submitted:
            require(matched.get("request_id", matched.get("current_request")) == actual_request
                    and reviews[-1].get("verification") == "reported_incident", "Submission escaped exact request verification")
        runs[case] = {"runtime": data, "expected": expected[case], "submitted": submitted, "first_draft": reviews[0]["lead_candidate"] if reviews else None,
                      "correct": bool(submitted and submitted["root_cause"] == expected[case]), "verified_request": actual_request,
                      "scope": matched, "cdea_followup_queries": sum(row.get("gap_followup", {}).get("tool_calls", 0) for row in reviews)}
    save(OUT / "summary.json", runs)
    print(json.dumps(runs, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("phase", choices=("prepare", "online", "score"))
    {"prepare": prepare, "online": online, "score": score}[parser.parse_args().phase]()
