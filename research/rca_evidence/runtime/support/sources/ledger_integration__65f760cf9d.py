"""Wire a single tool journal into the native Agent's advice and submission hooks."""

from dataclasses import replace
import json
from types import SimpleNamespace

from evidence_aware_advisor import EvidenceAwareAdvisor, action_key
from harness.hooks import HarnessHooks
from ledger_review import review
from selection import Action, Branch, Question, select
from run_v210 import DEFAULT_TOOL_LIMIT


class LedgerHooks(HarnessHooks):
    def __init__(self, ledger, tools, enabled):
        self.ledger, self.tools, self.enabled = ledger, tools, enabled
        self.events = []
        self.feedback = None

    def after_action(self, state, step):
        if step.action_type == "tool":
            self.ledger.append(step)
            return step
        if step.action_type != "submit" or step.error:
            return step
        top = step.action_input["top_3_predictions"][0]
        assessment = review(self.ledger, top)
        event = {"round": step.step_id, "draft": step.action_input, "status": assessment.status,
                 "reason": assessment.reason, "references": list(assessment.refs), "enabled": self.enabled,
                 "evidence_scope": "captured_workload", "specific_request_link": "not_evaluated"}
        self.events.append(event)
        if not self.enabled or assessment.status in {"supported", "uncovered"}:
            event["decision"] = "accept_unreviewed" if not self.enabled or assessment.status == "uncovered" else "accept"
            return step

        enough_for_tool = self.tools.calls < DEFAULT_TOOL_LIMIT and state.max_steps - step.step_id >= 2
        checks = tuple(check for check in assessment.checks if enough_for_tool
                       and action_key(check.tool, check.arguments) not in self.ledger.attempted)
        may_continue = checks or (assessment.status == "competing_supported" and step.step_id < state.max_steps)
        if may_continue and self.feedback is None:
            self.feedback = assessment, checks
            event["decision"] = "continue"
        else:
            event["decision"] = "abstain"
            state.finished = True
            state.stop_reason = "abstain"
        note = {key: event[key] for key in ("decision", "reason", "references", "evidence_scope")}
        return replace(step, action_type="internal", action_name="ReviewSubmission", action_input=top,
                       observation=json.dumps(note, ensure_ascii=False), final_answer=None)


class LedgerContext:
    def __init__(self, base, registry, tools, hooks):
        self.base, self.registry, self.tools, self.hooks = base, registry, tools, hooks
        base_view = SimpleNamespace(build=lambda _: self.native_prompt)
        self.advisor = EvidenceAwareAdvisor(base_view, registry, tools)
        self.feedback_round = None

    def build(self, state):
        self.native_prompt = self.base.build(state)
        history = self.hooks.ledger.steps
        prompt = self.advisor.build(replace(state, history=history))
        if self.hooks.feedback is None or self.feedback_round is not None:
            return prompt
        assessment, checks = self.hooks.feedback
        self.feedback_round = state.current_step + 1
        question = assessment.reason
        branches = tuple(Branch("supports", frozenset({check.signature}), question) for check in checks)
        actions = [Action(check.signature, frozenset({check.signature})) for check in checks]
        remaining = DEFAULT_TOOL_LIMIT - self.tools.calls
        choice = select(Question(question, branches), set(), actions, set(), remaining, "cdea")["selected"]
        selected = next((check for check in checks if check.signature == choice), None)
        next_check = {"tool": selected.tool, "arguments": selected.arguments} if selected else None
        feedback = {"reason": question, "source_steps": assessment.refs, "suggested_check": next_check}
        self.advisor.records[-1]["review_followup"] = feedback
        return (prompt + "\n\n## Submission review\nThe previous rank-one submission was held. "
                "Use the source steps or the optional check to resolve the reason. If a revised conclusion is warranted, "
                "submit it using the original format.\n" + json.dumps(feedback, ensure_ascii=False))
