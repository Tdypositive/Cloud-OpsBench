"""Assemble a frozen diagnostic run with explicit scope-policy components."""

import json
from dataclasses import asdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "v3.1控制器路由在线验收"
sys.path.insert(0, str(PRIOR))
import run_v31_r3 as previous

r, core, common = previous.r, previous.core, previous.common
save, sha, require = previous.save, previous.sha, previous.require


def dispatch(case, output, settings, sdk, make_asrs, context_class):
    output.mkdir(parents=True, exist_ok=False)
    snapshot = core.Snapshot(core.SOURCE, case)
    skills = core.SymptomDagRegistry.load(core.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    goal = ("Diagnose the verified fault in this snapshot." if settings.goal == r.SNAPSHOT_GOAL
            else "Explain the specifically reported failure using evidence for the same request.")
    question = (f"The Kubernetes environment in namespace {snapshot.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snapshot.public['query']}'. {goal}")
    state = core.CaseState("case", "boutique", question, max_steps=settings.models, metadata={"namespace": snapshot.namespace})
    ledger = core.EvidenceLedger(snapshot.namespace)
    tools = r.BudgetedTools(snapshot.registry, ledger, state, settings)
    parser = core.OutputParser()
    description = core.render_tools_description(snapshot.registry)
    history = r.HistoryContext if tools.guarded else core.ContextBuilder
    base = history.from_system_prompt(description, skills, core.build_expected_output("boutique"))
    model = core.BudgetModel(r.with_token_limit(sdk, settings.diagnostic_tokens), state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    hooks = (make_asrs(ledger, tools, agent, snapshot.registry, description,
                       settings=settings, review_model=r.ReviewView(model, sdk, settings))
             if settings.stopping == "asrs" else r.SharedTap(ledger, tools))
    context = context_class(base, snapshot.registry, tools, hooks, agent, settings) if tools.guarded else base
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    return finish(output, case, settings, state, parser, model, tools, ledger, hooks, context)


def finish(output, case, settings, state, parser, model, tools, ledger, hooks, context):
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    payload = {"accepted_payload": json.loads(state.final_answer), "validate_submit": parser.validate_submit_payload} if status == "accept" else {}
    trace = core.record_decision(trace, "abstain" if status == "run_failure" else status, **payload)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    routes = {"controller": getattr(hooks, "controller_runs", []), "service_discovery": getattr(hooks, "discoveries", []),
              "address": getattr(hooks, "address_runs", []), "quota_evidence": getattr(hooks, "quota_notices", [])}
    artifacts = {"trace": trace, "ledger": ledger.entries, "queries": tools.receipts, "reviews": hooks.events,
                 "advice": context.advisor.records if tools.guarded else [], "routing": routes,
                 "blocked_actions": tools.rejected, "reused_evidence": tools.reused}
    for name, value in artifacts.items():
        save(output / f"{name}.json", value)
    answer, _ = core.extract_final_answer_payload(core.read_agent_case_for_evaluation(output / "trace.json"))
    require(bool(answer) == (status == "accept") and tools.calls <= settings.tools
            and len(model.records) <= settings.models, "Submission or budget differs from the official reader's protocol")
    result = {"case": case, "settings": asdict(settings), "status": status, "tools": tools.calls,
              "model_calls": len(model.records), "reviews": sum(len(e.get("review_attempts", ())) for e in hooks.events),
              "predictions": (answer or {}).get("top_3_predictions", []),
              "quota_prompts_ready": len(routes["quota_evidence"]),
              "controller_queries": sum(len(e.get("unified_followups", ())) for e in routes["controller"]),
              "scope_statuses": [e["scope_finding"]["status"] for e in hooks.events if e.get("scope_finding")]}
    save(output / "result.json", result)
    return result
