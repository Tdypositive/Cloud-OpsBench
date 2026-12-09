"""Unified v3.1 runner with an independently switchable CPU quota verifier."""

import argparse
from collections import Counter
from dataclasses import asdict, replace
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
DUAL = HERE.parent
BASE = DUAL / "v3.1统一诊断入口"
QUOTA = DUAL / "准入配额范围核验预实验"
OUT = HERE / "results"
sys.path[:0] = [str(BASE), str(QUOTA)]

import run_v31 as baseline
import run_quota_scope as prior
from quota_scope import QUOTA_SCOPE
from run_pairs import client, load, require, save, sha

r = baseline.r
core = r.core
common = baseline.common


class OnlineQuotaASRS(prior.QuotaAwareASRS):
    def grounded_submit(self, step, event, scope):
        if scope.scope != QUOTA_SCOPE:
            return super().grounded_submit(step, event, scope)
        fact = scope.details
        sample = fact["attempts"][0]
        summary = (f"Deployment {fact['deployment']} has an outstanding replica demand in {fact['namespace']}. "
                   f"Its active ReplicaSet {fact['replicaset']} recorded a rejection for {sample['quota']}. "
                   f"For {sample['dimension']}, used {sample['used']} plus requested {sample['requested']} "
                   f"exceeds the limit {sample['hard']}. Scope is the observed creation rejection.")
        value = step.action_input | {"key_evidence_summary": summary}
        require(core.OutputParser().validate_submit_payload(value) is None, "Grounded summary is malformed")
        event["submitted_evidence_summary"] = summary
        return replace(step, action_input=value, final_answer=json.dumps(value, ensure_ascii=False))


def dispatch(case, output, settings, sdk, quota_verifier):
    """Compose already-tested v3.1 policies with the quota hook."""
    output.mkdir(parents=True, exist_ok=False)
    snap = core.Snapshot(core.SOURCE, case)
    skills = core.SymptomDagRegistry.load(core.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    goal = ("Diagnose the verified fault in this snapshot." if settings.goal == r.SNAPSHOT_GOAL
            else "Explain the specifically reported failure using evidence for the same request.")
    question = (f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snap.public['query']}'. {goal}")
    state = core.CaseState("case", "boutique", question, max_steps=settings.models, metadata={"namespace": snap.namespace})
    description = core.render_tools_description(snap.registry)
    parser = core.OutputParser()
    ledger = core.EvidenceLedger(snap.namespace)
    tools = r.BudgetedTools(snap.registry, ledger, state, settings)
    builder = r.HistoryContext if tools.guarded else core.ContextBuilder
    base = builder.from_system_prompt(description, skills, core.build_expected_output("boutique"))
    model = core.BudgetModel(r.with_token_limit(sdk, settings.diagnostic_tokens), state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    if settings.stopping == "asrs":
        hook = OnlineQuotaASRS if quota_verifier else r.GoalAwareASRS
        hooks = hook(ledger, tools, agent, snap.registry, description, settings=settings,
                     review_model=r.ReviewView(model, sdk, settings))
    else:
        hooks = r.SharedTap(ledger, tools)
    context = r.RunContext(base, snap.registry, tools, hooks, agent, settings) if tools.guarded else base
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    payload = {"accepted_payload": json.loads(state.final_answer), "validate_submit": parser.validate_submit_payload} if status == "accept" else {}
    trace = core.record_decision(trace, "abstain" if status == "run_failure" else status, **payload)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    artifacts = {"trace": trace, "ledger": ledger.entries, "queries": tools.receipts, "reviews": hooks.events,
                 "advice": context.advisor.records if tools.guarded else [],
                 "routing": {"discovery": getattr(hooks, "discoveries", []), "address": getattr(hooks, "address_runs", [])},
                 "blocked_actions": tools.rejected, "reused_evidence": tools.reused}
    for key, value in artifacts.items():
        save(output / f"{key}.json", value)
    answer, _ = core.extract_final_answer_payload(core.read_agent_case_for_evaluation(output / "trace.json"))
    require(bool(answer) == (status == "accept") and tools.calls <= settings.tools
            and len(model.records) <= settings.models, "Unexpected decision or budget")
    scopes = [e["scope_finding"]["status"] for e in hooks.events if e.get("scope_finding")]
    result = {"case": case, "status": status, "settings": asdict(settings), "quota_verifier": quota_verifier,
              "tools": tools.calls, "model_calls": len(model.records),
              "model_status": dict(Counter(row["status"] for row in model.records)),
              "reviews": sum(len(e.get("review_attempts", ())) for e in hooks.events),
              "predictions": (answer or {}).get("top_3_predictions", []), "scope_statuses": scopes}
    save(output / "result.json", result)
    return result


def inputs():
    paths = (Path(__file__), HERE / "验收协议.md", QUOTA / "results/plan.json", QUOTA / "results/summary.json",
             QUOTA / "results/mixed_bound_audit.json", BASE / "验收报告.md")
    return prior.inputs() | {str(p): sha(p.read_bytes()) for p in paths}


def prepare(args, folder):
    require(args.case and re.fullmatch(r"boutique/[a-z_]+/\d+", args.case), "Expected a Boutique case")
    require((core.SOURCE / "benchmark" / args.case / "metadata.json").is_file(), "Unknown case")
    settings = r.Settings(acquisition=args.acquisition, stopping=args.stopping, goal=args.goal,
                          uncovered=args.uncovered, review_format=args.review_format, tools=args.tools,
                          models=args.models, diagnostic_tokens=args.diagnostic_tokens, review_tokens=args.review_tokens)
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "plan.json", {"runtime_revision": "v3.1-r2", "proposal": "v3.1", "case": args.case,
                                "quota_verifier": args.quota_verifier == "on", "settings": asdict(settings), "files": inputs(),
                                "snapshots": common.snapshot_files(core.SOURCE, [{"case": args.case}]),
                                "provider_settings": common.SETTINGS})
    print(json.dumps({"case": args.case, "quota_verifier": args.quota_verifier, "settings": asdict(settings)}), flush=True)


def checked(folder):
    plan = load(folder / "plan.json")
    require(plan["files"] == inputs() and plan["provider_settings"] == common.SETTINGS
            and plan["snapshots"] == common.snapshot_files(core.SOURCE, [{"case": plan["case"]}]), "Frozen inputs changed")
    return plan


def replay_check(folder):
    checked(folder)
    off = prior.replay(r.GoalAwareASRS, r.SNAPSHOT_GOAL)
    on = prior.replay(OnlineQuotaASRS, r.SNAPSHOT_GOAL)
    strict = prior.replay(OnlineQuotaASRS, r.INCIDENT_GOAL)
    require(off["decision"] == "abstain" and on["decision"] == "accept" and strict["decision"] == "abstain",
            "Scope switch failed on the archived case")
    mixed = load(QUOTA / "results/mixed_bound_audit.json")
    require(mixed["finding"]["status"] == "competing", "Recorded real competing mechanism was lost")
    save(folder / "replay.json", {"off": off, "on": on, "incident_goal": strict, "archived_competing_guard": mixed["finding"],
                                 "external_requests": 0, "platform_queries": 0})
    print(json.dumps({"archive_off": off["decision"], "archive_on": on["decision"], "archive_incident": strict["decision"]}))


def online(folder):
    plan = checked(folder)
    require((folder / "replay.json").is_file(), "Finish the archive check first")
    settings = r.Settings(**plan["settings"])
    with client() as sdk:
        result = dispatch(plan["case"], folder / "live", settings, sdk, plan["quota_verifier"])
    record = {"runtime": result}
    if settings.goal == r.SNAPSHOT_GOAL:
        label = load(core.SOURCE / "benchmark" / plan["case"] / "metadata.json")["result"]
        record["official_snapshot_score"] = common.prediction_scores(result["predictions"], label)
    save(folder / "scored.json", record)
    print(json.dumps(record, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("phase", choices=("prepare", "replay", "online", "verify-request"))
    p.add_argument("--run", required=True)
    p.add_argument("--case")
    p.add_argument("--quota-verifier", choices=("on", "off"), default="on")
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
        baseline.verify_request(args.input, args.platform, folder)
    else:
        (replay_check if args.phase == "replay" else online)(folder)
