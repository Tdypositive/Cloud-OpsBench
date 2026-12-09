"""Unified v3.1 entry with switchable controller discovery."""

import argparse
from collections import Counter
from dataclasses import asdict, replace
import json
from pathlib import Path
import re
from types import SimpleNamespace

import controller_online as policy
from controller_route_audit import unpack
from run_pairs import client, load, require, save, sha

HERE = Path(__file__).resolve().parent
OUT = HERE / "results"
previous, r, core = policy.previous, policy.r, policy.core
common = previous.common
REFERENCE = previous.OUT / "quota-live-20261206"


def frozen_files():
    paths = (Path(__file__), Path(policy.__file__), HERE / "验收协议.md", policy.PRIOR / "controller_route_audit.py",
             REFERENCE / "plan.json", REFERENCE / "live/trace.json", REFERENCE / "controller_route_audit.json")
    return previous.inputs() | {str(file): sha(file.read_bytes()) for file in paths}


def prepare(args, target):
    require(args.case and re.fullmatch(r"boutique/[a-z_]+/\d+", args.case), "Expected one Boutique scenario")
    require((core.SOURCE / "benchmark" / args.case / "metadata.json").is_file(), "Missing benchmark case")
    settings = r.Settings(acquisition=args.acquisition, stopping=args.stopping, goal=args.goal, uncovered=args.uncovered,
                          review_format=args.review_format, tools=args.tools, models=args.models,
                          diagnostic_tokens=args.diagnostic_tokens, review_tokens=args.review_tokens)
    plan = {"case": args.case, "proposal": "v3.1", "runtime_revision": "v3.1-r3",
                                "settings": asdict(settings), "controller_route": args.controller_route == "on",
                                "files": frozen_files(), "inputs": common.snapshot_files(core.SOURCE, [{"case": args.case}]),
                                "model": common.SETTINGS}
    target.mkdir(parents=True, exist_ok=False)
    save(target / "plan.json", plan)
    print(json.dumps({"case": args.case, "settings": asdict(settings), "controller_route": args.controller_route}), flush=True)


def checked(folder):
    plan = load(folder / "plan.json")
    require(plan["files"] == frozen_files() and plan["model"] == common.SETTINGS
            and plan["inputs"] == common.snapshot_files(core.SOURCE, [{"case": plan["case"]}]), "Frozen settings or case changed")
    return plan


def replay(folder):
    checked(folder)
    trace = load(REFERENCE / "live/trace.json")
    originals = load(previous.prior.NATIVE / "trace.json")
    case = "boutique/admission/19"
    snap = core.Snapshot(core.SOURCE, case)
    baseline = [unpack(s) for s in trace["steps"] if s["action_type"] == "tool" and s["step_id"] <= 8]
    prior_calls = {core.action_key(s["action_name"], s["action_input"]): s for s in originals["steps"]
                   if s["action_name"] == "DescribeResource"}

    def check(enabled, models_left, wrong_scope):
        final = baseline[-1]
        if wrong_scope:
            ip, = [item for item in final.observation.split() if item.startswith("10.")]
            final = replace(final, observation=final.observation.replace(ip, "10.0.0.1"))
        ledger = core.EvidenceLedger(snap.namespace)
        for step in baseline[:-1]:
            ledger.append(step)
        settings = r.Settings()
        state = core.CaseState("case", "boutique", trace["question"], max_steps=settings.models,
                               current_step=final.step_id-1, metadata=trace["metadata"])
        tools = r.BudgetedTools(snap.registry, ledger, state, settings)
        observed = []

        def execute(tool, args):
            key = core.action_key(tool, args)
            require(key in prior_calls and key not in observed, "Unexpected query in deterministic test")
            observed.append(key)
            row = prior_calls[key]
            return {"success": not row["error"], "observation": row["observation"], "error": row["error"]}

        tools.backend = SimpleNamespace(execute=execute)
        agent = SimpleNamespace(remaining=models_left, model=SimpleNamespace())
        hooks = policy.ControllerASRS(ledger, tools, agent, snap.registry, "", settings=settings,
                                      review_model=agent.model, controller_route=enabled)
        hooks.after_action(state, final)
        require(len(observed) == tools.calls, "Replayed read count differs")
        return {"reads": tools.calls, "events": hooks.controller_runs, "candidate": hooks.controller_evidence}

    result = {"on": check(True, 20, False), "off": check(False, 20, False),
              "budget_guard": check(True, 1, False), "wrong_service": check(True, 20, True)}
    require(result["on"]["reads"] == 2 and result["on"]["candidate"]["finding"]["status"] == "supported",
            "Expected two valid controller reads")
    require(result["on"]["candidate"]["finding"]["details"]["incident_link"] == "unverified", "Scope boundary lost")
    require(all(result[x]["reads"] == 0 for x in ("off", "budget_guard", "wrong_service")), "An inactive route invoked a read")
    save(folder / "replay.json", {"results": result, "new_tool_queries": 0, "new_model_calls": 0})
    print(json.dumps({k: v["reads"] for k, v in result.items()}), flush=True)


def dispatch(case, output, settings, sdk, enabled):
    output.mkdir(parents=True, exist_ok=False)
    snap = core.Snapshot(core.SOURCE, case)
    skills = core.SymptomDagRegistry.load(core.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    goal = ("Diagnose the verified fault in this snapshot." if settings.goal == r.SNAPSHOT_GOAL
            else "Explain the specifically reported failure using evidence for the same request.")
    state = core.CaseState("case", "boutique", f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                           f"A high-level symptom has been reported: '{snap.public['query']}'. {goal}",
                           max_steps=settings.models, metadata={"namespace": snap.namespace})
    ledger = core.EvidenceLedger(snap.namespace)
    tools = r.BudgetedTools(snap.registry, ledger, state, settings)
    parser = core.OutputParser()
    description = core.render_tools_description(snap.registry)
    builder = r.HistoryContext if tools.guarded else core.ContextBuilder
    base = builder.from_system_prompt(description, skills, core.build_expected_output("boutique"))
    model = core.BudgetModel(r.with_token_limit(sdk, settings.diagnostic_tokens), state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    hooks = (policy.ControllerASRS(ledger, tools, agent, snap.registry, description, settings=settings,
                                   review_model=r.ReviewView(model, sdk, settings), controller_route=enabled)
             if settings.stopping == "asrs" else r.SharedTap(ledger, tools))
    context = policy.ControllerContext(base, snap.registry, tools, hooks, agent, settings) if tools.guarded else base
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    accepted = {"accepted_payload": json.loads(state.final_answer), "validate_submit": parser.validate_submit_payload} if status == "accept" else {}
    trace = core.record_decision(trace, "abstain" if status == "run_failure" else status, **accepted)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    controller = getattr(hooks, "controller_runs", [])
    routing = {"controller": controller, "service_discovery": getattr(hooks, "discoveries", []),
               "address": getattr(hooks, "address_runs", [])}
    artifacts = {"trace": trace, "ledger": ledger.entries, "queries": tools.receipts, "reviews": hooks.events,
                 "advice": context.advisor.records if tools.guarded else [], "routing": routing,
                 "blocked_actions": tools.rejected, "reused_evidence": tools.reused}
    for name, result in artifacts.items():
        save(output / f"{name}.json", result)
    answer, _ = core.extract_final_answer_payload(core.read_agent_case_for_evaluation(output / "trace.json"))
    require(bool(answer) == (status == "accept") and tools.calls <= settings.tools
            and len(model.records) <= settings.models, "Submission or actual budget differs")
    result = {"case": case, "status": status, "settings": asdict(settings), "controller_route": enabled, "tools": tools.calls,
              "model_calls": len(model.records), "reviews": sum(len(e["review_attempts"]) for e in hooks.events),
              "controller_queries": sum(len(e.get("unified_followups", ())) for e in controller),
              "controller_findings": [e["finding"]["status"] for e in controller],
              "predictions": (answer or {}).get("top_3_predictions", []),
              "scope_status": [e["scope_finding"]["status"] for e in hooks.events if e.get("scope_finding")]}
    save(output / "result.json", result)
    return result


def online(folder):
    plan = checked(folder)
    require((folder / "replay.json").is_file(), "Complete the archive check first")
    settings = r.Settings(**plan["settings"])
    with client() as sdk:
        actual = dispatch(plan["case"], folder / "live", settings, sdk, plan["controller_route"])
    result = {"runtime": actual}
    if settings.goal == r.SNAPSHOT_GOAL:
        standard = load(core.SOURCE / "benchmark" / plan["case"] / "metadata.json")["result"]
        result["official_snapshot_score"] = common.prediction_scores(actual["predictions"], standard)
    save(folder / "scored.json", result)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=("prepare", "replay", "online", "verify-request"))
    p.add_argument("--run", required=True)
    p.add_argument("--case")
    p.add_argument("--controller-route", choices=("on", "off"), default="on")
    p.add_argument("--acquisition", choices=core.ACQUISITION, default="cdea")
    p.add_argument("--stopping", choices=core.STOPPING, default="asrs")
    p.add_argument("--goal", choices=(r.SNAPSHOT_GOAL, r.INCIDENT_GOAL), default=r.SNAPSHOT_GOAL)
    p.add_argument("--uncovered", choices=("hold", "model_only"), default="hold")
    p.add_argument("--review-format", choices=("original", "short_reason"), default="original")
    p.add_argument("--tools", type=int, default=20)
    p.add_argument("--models", type=int, default=30)
    p.add_argument("--diagnostic-tokens", type=int, default=550)
    p.add_argument("--review-tokens", type=int, default=550)
    p.add_argument("--input", type=Path)
    p.add_argument("--platform", choices=("loopback", "kubernetes"), default="loopback")
    args = p.parse_args()
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", args.run), "Use a simple unique run name")
    folder = OUT / args.run
    if args.phase == "prepare":
        prepare(args, folder)
    elif args.phase == "verify-request":
        previous.baseline.verify_request(args.input, args.platform, folder)
    else:
        (replay if args.phase == "replay" else online)(folder)
