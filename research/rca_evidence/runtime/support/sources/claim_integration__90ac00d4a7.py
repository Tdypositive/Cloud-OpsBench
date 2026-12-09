"""Use a shared model budget for diagnosis and source-checked review."""

from dataclasses import replace
import json

from claim_review import parse_review, review_prompt, select_check, validated_arguments
from ledger_integration import LedgerContext, LedgerHooks
from run_new_pairs import NativeTools
from run_v210 import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT


class AgentModel:
    def __init__(self, model, state):
        self.model, self.state = model, state

    def generate(self, prompt):
        result = self.model.generate(prompt)
        if self.remaining == 0 and not self.state.finished:
            self.state.finished = True
            self.state.stop_reason = "max_steps"
        return result

    @property
    def remaining(self):
        return DEFAULT_MODEL_LIMIT - len(self.model.records)


class SnapshotTools(NativeTools):
    """Prior successful reads remain available in the current immutable snapshot."""

    def __init__(self, backend, state, ledger, registry):
        super().__init__(backend, state)
        self.ledger, self.registry = ledger, registry
        self.reused = {}

    def execute(self, tool, arguments):
        args = validated_arguments(tool, arguments, self.registry, self.ledger.namespace)
        if args is not None:
            for entry in reversed(self.ledger.entries):
                if entry["tool"] != tool or entry["status"] != "observed":
                    continue
                prior = validated_arguments(tool, entry["args"], self.registry, self.ledger.namespace)
                if args == prior:
                    self.reused[self.state.current_step + 1] = entry["step"]
                    brief = f"The identical snapshot query already succeeded at Step {entry['step']}. Use that result. "
                    return {"success": True, "observation": brief + "Choose a different check or submit.",
                            "error": None, "latency": None}
        return super().execute(tool, arguments)


class ClaimHooks(LedgerHooks):
    def __init__(self, ledger, tools, agent, registry, tool_description):
        super().__init__(ledger, tools, enabled=True)
        self.agent, self.registry, self.tool_description = agent, registry, tool_description
        self.pending = None

    def after_action(self, state, step):
        if step.action_type == "tool" and step.step_id in self.tools.reused:
            return replace(step, action_type="internal", action_name="ReuseObservation",
                           action_input={"source_step": self.tools.reused[step.step_id], "requested_tool": step.action_name})
        if step.action_type != "submit" or step.error:
            return super().after_action(state, step)

        draft = step.action_input
        event = {"round": step.step_id, "draft": draft, "scope": "captured_snapshot"}
        self.events.append(event)
        if self.agent.remaining == 0:
            return self.hold(state, step, event, "max_steps", "No model calls remain for evidence review.")

        model_call = self.agent.model.generate(review_prompt(state.question, self.ledger, draft, self.tool_description))
        record = self.agent.model.records[-1]
        event["review_model_call"] = record["round"]
        if state.stop_reason == "run_failure":
            return self.hold(state, step, event, "run_failure", "Evidence review request failed.")

        assessment = parse_review(model_call["text"], self.ledger) if record.get("finish_reason") == "stop" else None
        if assessment is None:
            return self.hold(state, step, event, "abstain", "Evidence review did not return valid source citations or format.")
        event.update(verdict=assessment["verdict"], evidence=assessment["evidence"], reason=assessment["reason"])
        if assessment["verdict"] == "supported":
            event["decision"] = "accept"
            return step

        selected, candidates = select_check(assessment["checks"], self.ledger, self.registry)
        event["valid_checks"] = candidates
        can_query = selected is not None and self.tools.calls < DEFAULT_TOOL_LIMIT and self.agent.remaining >= 3
        can_rerank = assessment["verdict"] == "conflict" and self.agent.remaining >= 2
        if len(self.events) == 1 and (can_query or can_rerank):
            self.pending = {"reason": assessment["reason"], "evidence": assessment["evidence"],
                            "selected_check": selected if can_query else None}
            event["selected_check"] = self.pending["selected_check"]
            return self.hold(state, step, event, "continue", assessment["reason"])
        return self.hold(state, step, event, "abstain", assessment["reason"])

    @staticmethod
    def hold(state, step, event, decision, reason):
        event.update(decision=decision, reason=reason)
        if decision != "continue":
            state.finished = True
            state.stop_reason = decision
        return replace(step, action_type="internal", action_name="ReviewSubmission",
                       action_input=step.action_input["top_3_predictions"][0],
                       observation=json.dumps({"decision": decision, "reason": reason}, ensure_ascii=False),
                       final_answer=None)


class ClaimContext(LedgerContext):
    def build(self, state):
        prompt = super().build(state)
        if self.hooks.pending is None:
            return prompt
        feedback = self.hooks.pending
        self.hooks.pending = None
        self.advisor.records[-1]["review_followup"] = feedback
        return (prompt + "\n\n## Evidence review\nThe prior submission was held for this evidence gap. "
                "Use the suggested check when useful or use the cited observations to reconsider the claim. "
                "Return a single short action in the original format.\n" + json.dumps(feedback, ensure_ascii=False))
