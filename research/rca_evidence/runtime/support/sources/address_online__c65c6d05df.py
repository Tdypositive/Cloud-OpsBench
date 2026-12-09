"""Attach source-checked address evidence to the unified Agent loop."""

from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
UNIFIED = HERE.parent / "统一入口预实验"
PRIOR = HERE.parent / "具名Pod地址补查预实验"
DECLARATION = HERE.parent / "服务取证掉队复盘预实验"
sys.path[:0] = [str(UNIFIED), str(PRIOR), str(DECLARATION)]

import unified_runtime as core
from pod_address_followup import route
from scope_gate import ScopeFinding
from service_evidence import declared_hints


NEEDED_CHECKS = {"need_pod_binding": 3, "need_container_environment": 2, "need_controller_owner": 1}
MEMO_TOOLS = {"GetAppYAML", "GetResources", "DescribeResource"}
VERIFIED = "verified_running_pod_configuration"


class AddressASRS(core.UnifiedASRS):
    def __init__(self, *args, review_model, strategy):
        super().__init__(*args, review_model=review_model, strategy=strategy)
        self.base_scope = self.scope_assessor
        self.scope_assessor = self.address_scope
        self.address_runs = []
        self.address_findings = []

    def address_scope(self, ledger, candidate):
        matches = [row for row in self.address_findings
                   if all(row["candidate"][k] == candidate[k] for k in ("fault_object", "root_cause"))]
        if not matches:
            return self.base_scope(ledger, candidate)
        if len(matches) != 1:
            return ScopeFinding("unresolved", "observed_running_pod_configuration",
                                "Several address observations still require separation.")
        finding, = matches
        if finding["status"] != VERIFIED:
            return ScopeFinding("unresolved", "observed_running_pod_configuration",
                                "The declared address needs observed running Pod and controller evidence.",
                                tuple(finding.get("source_steps", ())), finding)
        return ScopeFinding("supported", finding["scope"],
                            "The bound Ready Pod has an address whose port is absent from the target Service.",
                            tuple(finding["source_steps"]), finding)

    def follow_address(self, hint, trigger):
        event = {"trigger_step": trigger, "hint": hint}
        while True:
            findings = route(self.ledger, hint)
            check = findings.get("next_check")
            remaining = self.tool_limit - self.tools.calls
            needed = NEEDED_CHECKS.get(findings["status"])
            if not check:
                break
            if needed is None or remaining < needed or self.agent.remaining < 2:
                event["left_unresolved"] = "shared_budget"
                break
            if not self.follow_check({findings["status"]: check}, findings["status"], event):
                event["left_unresolved"] = "no_admissible_new_action"
                break
        event["finding"] = findings
        event["remaining_tools"] = self.tool_limit - self.tools.calls
        self.address_runs.append(event)
        return findings

    def update_address(self, trigger):
        hints = declared_hints(self.ledger)
        if not hints:
            self.address_findings = []
            return
        self.address_findings = [route(self.ledger, hint) for hint in hints]
        if len(hints) == 1 and self.address_findings[0].get("next_check"):
            self.address_findings = [self.follow_address(hints[0], trigger)]

    def after_action(self, state, step):
        result = super().after_action(state, step)
        if (step.action_type == "tool" and step.action_name in MEMO_TOOLS
                and result.action_type == "tool" and not result.error and not state.finished):
            self.update_address(step.step_id)
        if result.action_type == "submit" and not result.error and self.events:
            event = self.events[-1]
            proof = event.get("scope_finding") or {}
            details = proof.get("details") or {}
            if proof.get("status") == "supported" and details.get("status") == VERIFIED:
                summary = (f"Ready Pod {details['pod']} is owned by {details['deployment']}. Its "
                           f"{details['container']} container has {details['env']} set to "
                           f"{details['observed_container_address']}. The target Service publishes "
                           f"TCP ports {details['published_target_ports']}. Evidence scope is the observed "
                           "Pod configuration.")
                payload = result.action_input | {"key_evidence_summary": summary}
                core.require(core.OutputParser().validate_submit_payload(payload) is None, "Malformed terminal answer")
                event["submitted_evidence_summary"] = summary
                return replace(result, action_input=payload, final_answer=json.dumps(payload, ensure_ascii=False))
        return result


class AddressClaimContext(core.ClaimContext):
    def build(self, state):
        prompt = super().build(state)
        if not self.hooks.address_findings:
            return prompt
        return (prompt + "\n\n## Observed address evidence\n"
                "These evidence records use the same investigation ledger. The scope is the available snapshot. "
                "A verified value does not establish which connection caused the reported error.\n"
                + json.dumps(self.hooks.address_findings, ensure_ascii=False))


def dispatch(case, output, sdk):
    """Run the address extension on top of the same shared ledgers and budgets."""
    output.mkdir(parents=True, exist_ok=False)
    snapshot = core.Snapshot(core.SOURCE, case)
    skills = core.SymptomDagRegistry.load(core.SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    question = (f"The Kubernetes environment in namespace {snapshot.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snapshot.public['query']}'. Diagnose the root cause of this incident.")
    state = core.CaseState("case", "boutique", question, max_steps=core.DEFAULT_MODEL_LIMIT,
                           metadata={"namespace": snapshot.namespace})
    parser = core.OutputParser()
    description = core.render_tools_description(snapshot.registry)
    base_context = core.ContextBuilder.from_system_prompt(description, skills, core.build_expected_output("boutique"))
    ledger = core.EvidenceLedger(snapshot.namespace)
    backend = core.ToolExecutor(snapshot.registry)
    reads = []

    def execute(tool, args):
        response = backend.execute(tool, args)
        reads.append({"tool": tool, "arguments": args, "observation_sha256": core.sha(
            (response.get("observation") or "").encode()), "error": response.get("error")})
        return response

    tools = core.SnapshotTools(SimpleNamespace(execute=execute), state, ledger, snapshot.registry)
    model = core.BudgetModel(sdk, state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    hooks = AddressASRS(ledger, tools, agent, snapshot.registry, description, review_model=core.structured_review_view(model),
                        strategy="cdea")
    hooks.repair_used = True
    context = AddressClaimContext(base_context, snapshot.registry, tools, hooks)
    context.advisor = core.UnifiedAdvisor(SimpleNamespace(build=lambda _: context.native_prompt),
                                         snapshot.registry, tools, "cdea")
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = core.sha(step.pop("prompt").encode())
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    kwargs = {"accepted_payload": json.loads(state.final_answer), "validate_submit": parser.validate_submit_payload} if status == "accept" else {}
    trace = core.record_decision(trace, "abstain" if status == "run_failure" else status, **kwargs)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    core.save(output / "trace.json", trace)
    core.save(output / "ledger.json", {"entries": ledger.entries})
    core.save(output / "queries.json", reads)
    core.save(output / "reviews.json", hooks.events)
    core.save(output / "routing.json", {"runs": hooks.address_runs, "findings": hooks.address_findings})
    core.save(output / "advice.json", {"recommendations": context.advisor.records, "selections": context.advisor.selections})
    answer, _ = core.extract_final_answer_payload(core.read_agent_case_for_evaluation(output / "trace.json"))
    core.require(bool(answer) == (status == "accept") and tools.calls == len(reads)
                 and len(reads) <= core.DEFAULT_TOOL_LIMIT and len(model.records) <= core.DEFAULT_MODEL_LIMIT,
                 "Budget or official reading differs")
    outcome = {"case": case, "status": status, "predictions": (answer or {}).get("top_3_predictions", []),
               "tools": len(reads), "model_calls": len(model.records),
               "model_response_status": dict(Counter(row["status"] for row in model.records)),
               "reviews": sum(len(e["review_attempts"]) for e in hooks.events),
               "address_followups": sum(len(e.get("unified_followups", ())) for e in hooks.address_runs),
               "address_verification": [f["status"] for f in hooks.address_findings]}
    core.save(output / "result.json", outcome)
    return outcome
