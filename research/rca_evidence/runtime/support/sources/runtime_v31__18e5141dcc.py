"""Shared v3.1 snapshot runtime with resizable budgets and explicit stopping scope."""

from collections import Counter
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from pydantic import ValidationError

HERE = Path(__file__).resolve().parent
DUAL = HERE.parent
sys.path[:0] = [str(DUAL / name) for name in ("快照与报障分层停止预实验", "具名服务发现在线预实验",
                                            "地址补查在线接入预实验", "统一入口预实验", "短理由复核预实验",
                                            "精简复核对照预实验")]

import unified_runtime as core
from address_online import AddressASRS
from claim_integration import ClaimHooks
from claim_review import select_check
from layered_address_stop import INCIDENT_GOAL, SNAPSHOT_GOAL, LayeredAddressASRS
from numbered_review import ReviewPacket
from scope_gate import ScopeFinding
from selection import Action, Branch, Question, select
from service_evidence import EvidenceReferenceContext
from short_reason_review import short_reason_prompt
from tools.snapshot import normalize_resource_type


@dataclass(frozen=True)
class Settings:
    acquisition: str = "cdea"
    stopping: str = "asrs"
    goal: str = SNAPSHOT_GOAL
    uncovered: str = "hold"
    review_format: str = "original"
    tools: int = 20
    models: int = 30
    diagnostic_tokens: int = 550
    review_tokens: int = 550

    def __post_init__(self):
        core.require(self.acquisition in core.ACQUISITION and self.stopping in core.STOPPING, "Unknown policy")
        core.require(self.goal in (SNAPSHOT_GOAL, INCIDENT_GOAL) and self.uncovered in ("hold", "model_only"),
                     "Unknown goal or uncovered policy")
        core.require(self.review_format in ("original", "short_reason"), "Unknown review format")
        core.require(all(type(n) is int and n > 0 for n in (self.tools, self.models, self.diagnostic_tokens, self.review_tokens)),
                     "Budgets must be positive integers")


class BudgetedTools:
    def __init__(self, registry, ledger, state, settings):
        self.registry, self.ledger, self.state, self.settings = registry, ledger, state, settings
        self.backend = core.ToolExecutor(registry)
        self.receipts, self.reused, self.rejected = [], {}, {}
        self.guarded = (settings.acquisition, settings.stopping) != ("native", "native")

    @property
    def calls(self):
        return len(self.receipts)

    @property
    def remaining(self):
        return self.settings.tools - self.calls

    def normalize(self, tool, args):
        schema = self.registry[tool].args_schema
        if schema is None:
            return {} if not args else None
        if set(args) - set(schema.model_fields):
            return None
        try:
            normalized = schema.model_validate(args, strict=True).model_dump(exclude_none=True)
        except ValidationError:
            return None
        # Canonicalization is for identity only. Preserve the authored argument values at dispatch.
        if "resource_type" in normalized:
            kind = normalize_resource_type(normalized["resource_type"])
            if kind is None:
                return None
            normalized["resource_type"] = kind
        return normalized

    def observed_file(self, app, path):
        for row in self.ledger.entries:
            if row["tool"] != "ListCodeFiles" or row["status"] != "observed" or row["args"].get("app_name") != app:
                continue
            try:
                value = json.loads(self.ledger.raw(row["step"]))
            except (ValueError, TypeError):
                continue
            files = value.get("files") if isinstance(value, dict) else None
            if isinstance(files, list) and value.get("service") == app and any(
                isinstance(item, dict) and item.get("path") == path for item in files):
                return True
        return False

    def reject(self, reason):
        self.rejected[self.state.current_step+1] = reason
        return {"success": False, "observation": None, "error": reason, "latency": 0.0}

    def execute(self, tool, args):
        if self.guarded:
            if tool not in self.registry:
                return self.reject("Use a registered tool from Available Tools.")
            normalized = self.normalize(tool, args)
            if normalized is None:
                return self.reject("Arguments do not match the registered tool schema.")
            if tool == "GetSourceCode" and not self.observed_file(args.get("app_name"), args.get("file_path")):
                return self.reject("List the named application's files before reading an unobserved path.")
            for row in reversed(self.ledger.entries):
                if row["tool"] == tool and row["status"] == "observed" and self.normalize(tool, row["args"]) == normalized:
                    self.reused[self.state.current_step+1] = row["step"]
                    return {"success": True, "observation": "A prior observation covers this immutable snapshot read.",
                            "error": None, "latency": 0.0}
        if self.remaining <= 0:
            return self.reject("The configured tool budget is exhausted. Use the existing evidence to submit or stop.")
        response = self.backend.execute(tool, args)
        self.receipts.append({"tool": tool, "arguments": args,
                              "observation_sha256": core.sha((response.get("observation") or "").encode()),
                              "error": response.get("error")})
        return response


class HistoryContext(EvidenceReferenceContext):
    @staticmethod
    def _format_step(step):
        if step.action_type == "internal" and step.action_name in ("ReviewSubmission", "RejectedToolAction"):
            return f"Step {step.step_id}\nEvidence status: {step.observation or step.error}"
        return EvidenceReferenceContext._format_step(step)


class BudgetAdvisor(core.EvidenceAwareAdvisor):
    def __init__(self, base, registry, tools, strategy):
        super().__init__(base, registry, tools)
        self.strategy = strategy

    def build(self, state):
        prompt = self.base_context.build(state)
        self.history, self.check_evidence, self.reminders = state.history, {}, []
        question, checks, refs = (self.choices(state) if self.tools.remaining > 0 and self.strategy != "native"
                                 else (None, [], []))
        scope = core.scheduling_scope(state)
        if scope:
            checks = [c for c in checks if not (c.tool == "GetResources"
                      and core.resource_type(c.arguments) == "deployments" and not c.arguments.get("name"))]
        actions = [Action(c.signature, frozenset({c.signature})) for c in checks]
        branches = tuple(Branch("supports", a.outputs, question) for a in actions)
        selected = select(Question(question, branches), set(), actions, set(), self.tools.remaining, self.strategy) if checks else {}
        pick = next((c for c in checks if c.signature == selected.get("selected")), None)
        suggested = self.new("check", {"tool": pick.tool, "arguments": pick.arguments}) if pick else None
        self.records.append({"round": state.current_step+1, "pool": [{"tool": c.tool, "arguments": c.arguments} for c in checks],
                             "decision": selected, "recommended": suggested, "source_steps": refs})
        if suggested:
            prompt += "\n\nVerified next-check suggestion from observed evidence. " + json.dumps(
                {"check": suggested, "source_steps": refs}, ensure_ascii=False)
        if self.tools.remaining == 0:
            prompt += "\n\nTool budget is exhausted. Use the recorded evidence to submit when supported."
        return prompt


class ReviewView:
    def __init__(self, model, sdk, settings):
        def create(**parameters):
            parameters.update(response_format={"type": "json_object"}, max_completion_tokens=settings.review_tokens)
            return sdk.chat.completions.create(**parameters)

        shim = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
        self.model = core.BudgetModel(shim, model.state, model.journal)
        self.model.records = self.records = model.records
        self.settings = settings

    def generate(self, prompt):
        if self.settings.review_format == "short_reason":
            prompt = short_reason_prompt(prompt)
        return self.model.generate(prompt)


class SharedTap(core.EvidenceTap):
    def after_action(self, state, step):
        if step.action_type == "tool" and step.step_id in self.tools.rejected:
            return replace(step, action_type="internal", action_name="RejectedToolAction",
                           observation=self.tools.rejected[step.step_id], error=None)
        return super().after_action(state, step)


class GoalAwareASRS(LayeredAddressASRS):
    def __init__(self, *args, settings, review_model):
        super().__init__(*args, review_model=review_model, strategy=settings.acquisition, goal=settings.goal)
        self.settings = settings
        self.tool_limit = settings.tools
        self.attribution_goal = "snapshot_current_placement" if settings.goal == SNAPSHOT_GOAL else INCIDENT_GOAL
        self.repair_used = True

    def after_action(self, state, step):
        if step.action_type == "tool" and step.step_id in self.tools.rejected:
            return replace(step, action_type="internal", action_name="RejectedToolAction",
                           observation=self.tools.rejected[step.step_id], error=None)
        if step.action_type != "submit" or step.error:
            if self.strategy == "native":
                return ClaimHooks.after_action(self, state, step)
            return super().after_action(state, step)
        packet = ReviewPacket.from_draft(self.ledger, step.action_input)
        lead = packet.candidates[packet.lead]
        event = {"round": step.step_id, "draft": step.action_input, "scope": self.settings.goal,
                 "lead_candidate": lead, "review_attempts": []}
        self.events.append(event)
        if self.agent.remaining <= 0:
            return self.hold(state, step, event, "max_steps", "The shared model budget cannot fund review.")
        review, _ = self.request_review(state, packet, event)
        if review is None:
            reason = "The numbered review could not be validated."
            if state.stop_reason == "run_failure":
                return self.hold(state, step, event, "run_failure", reason)
            return self.hold(state, step, event, "format_incomplete", reason)

        reviewed = packet.candidates[review["candidate_id"]]
        alternate = review["verdict"] == "supported" and reviewed["id"] != lead["id"]
        event.update(verdict=review["verdict"], reviewed_candidate=reviewed, evidence=review["evidence"],
                     alternate_supported=alternate)
        scope = self.base_scope(self.ledger, lead)
        if any(all(item["candidate"][key] == lead[key] for key in ("fault_object", "root_cause"))
               for item in self.address_findings):
            # Inspect the snapshot proof and report qualification separately.
            scope = AddressASRS.address_scope(self, self.ledger, lead)
        event["scope_finding"] = asdict(scope)
        if self.settings.goal == INCIDENT_GOAL:
            event["incident_attribution"] = {"status": "unresolved", "reason": "No independently matched request was supplied by this snapshot."}
            if scope.status == "supported":
                event["verified_snapshot"] = asdict(scope)
            return ClaimHooks.hold(state, step, event, "abstain", event["incident_attribution"]["reason"])

        if review["verdict"] == "supported" and not alternate:
            if scope.status == "supported":
                event.update(decision="accept", verification="observed_scope", reason=scope.reason)
                return self.grounded_submit(step, event, scope)
            if scope.status == "uncovered" and self.settings.uncovered == "model_only":
                event.update(decision="accept", verification="model_only_uncovered", reason=scope.reason)
                return step

        checks = list(review["checks"])
        if scope.details.get("suggested_tool") == "GetClusterConfiguration":
            checks.append({"tool": "GetClusterConfiguration", "arguments": {}, "basis": scope.refs[0],
                           "supports": "The claimed blocker excludes compatible recorded nodes.",
                           "challenges": "The compatible nodes have a different observed constraint."})
        selected, candidates = select_check(checks, self.ledger, self.registry)
        event["valid_checks"] = candidates
        can_query = selected and self.tools.remaining > 0 and self.agent.remaining >= 3
        can_rerank = (alternate or review["verdict"] == "conflict" or scope.status == "competing") and self.agent.remaining >= 2
        reason = scope.reason if review["verdict"] == "supported" and not alternate else (
            review["reason"] or "The model review and original ranking disagree.")
        decision = "continue" if len(self.events) == 1 and (can_query or can_rerank) else "abstain"
        if decision == "continue":
            self.pending = {"reason": reason, "lead_candidate": lead, "reviewed_candidate": reviewed,
                            "evidence": review["evidence"], "scope_finding": asdict(scope),
                            "selected_check": selected if can_query else None}
            event["selected_check"] = self.pending["selected_check"]
        result = self.hold(state, step, event, decision, reason)
        if result.action_type == "submit":
            event["verification"] = "observed_scope"
        return result

    def grounded_submit(self, step, event, scope):
        details = scope.details
        if details.get("status") == "verified_running_pod_configuration":
            summary = (f"Ready Pod {details['pod']} belongs to {details['deployment']}. Its {details['env']} is "
                       f"{details['observed_container_address']}. The target Service publishes TCP ports "
                       f"{details['published_target_ports']}. The reported request path remains unverified.")
        elif balances := details.get("remaining_bytes"):
            summary = (f"Pending Pod {details['pod']} requests at least {details['request_lower_bound_bytes']} bytes. "
                       f"The observed eligible nodes' request balances are {json.dumps(balances)} bytes.")
        else:
            return step
        payload = step.action_input | {"key_evidence_summary": summary}
        core.require(core.OutputParser().validate_submit_payload(payload) is None, "Grounded submission was malformed")
        event["submitted_evidence_summary"] = summary
        return replace(step, action_input=payload, final_answer=json.dumps(payload, ensure_ascii=False))


def with_token_limit(sdk, limit):
    def create(**params):
        params["max_completion_tokens"] = limit
        return sdk.chat.completions.create(**params)
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


class RunContext(core.ClaimContext):
    def __init__(self, base, registry, tools, hooks, agent, settings):
        super().__init__(base, registry, tools, hooks)
        self.advisor = BudgetAdvisor(SimpleNamespace(build=lambda _: self.native_prompt), registry, tools, settings.acquisition)
        self.agent, self.settings = agent, settings

    def build(self, state):
        prompt = super().build(state)
        findings = getattr(self.hooks, "address_findings", ())
        if findings:
            prompt += "\n\nVerified or pending address evidence. " + json.dumps(findings, ensure_ascii=False)
        if self.settings.stopping == "asrs" and self.agent.remaining == 2:
            prompt += "\n\nTwo model requests remain, including the required review. If the evidence supports a conclusion, submit your draft now."
        return prompt


def dispatch(case, output, settings, sdk, *, source=core.SOURCE):
    output.mkdir(parents=True, exist_ok=False)
    snap = core.Snapshot(source, case)
    skills = core.SymptomDagRegistry.load(source / "agents/cloudops_skill_agent/harness/skills/boutique")
    goal = ("Diagnose the verified fault in this snapshot." if settings.goal == SNAPSHOT_GOAL
            else "Explain the specifically reported failure using evidence for the same request.")
    question = (f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snap.public['query']}'. {goal}")
    state = core.CaseState("case", "boutique", question, max_steps=settings.models, metadata={"namespace": snap.namespace})
    parser = core.OutputParser()
    ledger = core.EvidenceLedger(snap.namespace)
    tools = BudgetedTools(snap.registry, ledger, state, settings)
    description = core.render_tools_description(snap.registry)
    builder = HistoryContext if tools.guarded else core.ContextBuilder
    base = builder.from_system_prompt(description, skills, core.build_expected_output("boutique"))
    model = core.BudgetModel(with_token_limit(sdk, settings.diagnostic_tokens), state, output / "model.jsonl")
    agent = core.CaseBudgetModel(model, state)
    # Review has its own output length, but exactly the same request journal.
    review = ReviewView(model, sdk, settings)
    hooks = (GoalAwareASRS(ledger, tools, agent, snap.registry, description, settings=settings, review_model=review)
             if settings.stopping == "asrs" else SharedTap(ledger, tools))
    advisor = None
    context = base
    if tools.guarded:
        context = RunContext(base, snap.registry, tools, hooks, agent, settings)
        advisor = context.advisor
    core.CloudOpsHarness(context, agent, parser, tools, core.NativeCapture(), skills, hooks=hooks).run_case(state)
    trace = state.to_dict()
    for step in trace["steps"]:
        step["prompt_sha256"] = core.sha(step.pop("prompt").encode())
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    kwargs = {"accepted_payload": json.loads(state.final_answer), "validate_submit": parser.validate_submit_payload} if status == "accept" else {}
    trace = core.record_decision(trace, "abstain" if status == "run_failure" else status, **kwargs)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    records = {"trace": trace, "ledger": ledger.entries, "queries": tools.receipts, "reviews": hooks.events,
               "advice": advisor.records if advisor else [],
               "routing": {"discovery": getattr(hooks, "discoveries", []), "address": getattr(hooks, "address_runs", [])},
               "blocked_actions": tools.rejected, "reused_evidence": tools.reused}
    for name, payload in records.items():
        core.save(output / f"{name}.json", payload)
    submitted, _ = core.extract_final_answer_payload(core.read_agent_case_for_evaluation(output / "trace.json"))
    core.require(bool(submitted) == (status == "accept"), "Official reader and stopping policy differ")
    core.require(tools.calls <= settings.tools and len(model.records) <= settings.models, "Budget exceeded")
    result = {"case": case, "settings": asdict(settings), "status": status,
              "predictions": (submitted or {}).get("top_3_predictions", []), "tools": tools.calls,
              "models": len(model.records), "model_status": dict(Counter(row["status"] for row in model.records)),
              "blocked_actions": len(tools.rejected), "reused": len(tools.reused),
              "verification": next((e.get("verification") for e in reversed(hooks.events)
                                    if e.get("decision") == "accept"), None)}
    core.save(output / "result.json", result)
    return result
