"""One native-agent entry point with selectable acquisition and stopping policies."""

import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "新快照阶段核验复测"
PHASE = HERE.parent / "备选解释作用阶段预实验"
sys.path[:0] = [str(PREVIOUS), str(PHASE)]

import run_fresh_placement_phase as prior
from budget_model import BudgetModel
from claim_integration import AgentModel, ClaimContext, SnapshotTools
from claim_review import select_check
from evaluation import extract_final_answer_payload, read_agent_case_for_evaluation
from evidence_aware_advisor import EvidenceAwareAdvisor, action_key
from evidence_ledger import EvidenceLedger
from harness.context import ContextBuilder
from harness.harness import CloudOpsHarness
from harness.hooks import HarnessHooks
from placement_phase import PlacementPhaseHooks, SNAPSHOT_PLACEMENT
from run_pairs import DEFAULT_MODEL_LIMIT, DEFAULT_TOOL_LIMIT, NativeCapture, NativeTools, Snapshot, record_decision, require, save, sha
from runtime.contracts import build_expected_output
from runtime.core import CaseState, OutputParser, StepRecord, ToolExecutor
from runtime.skills import SymptomDagRegistry
from scope_gate import MEMORY, memory_request_lower_bound
from scoped_advisor import resource_type, scheduling_scope
from selection import Action, Branch, Question, select
from structured_review_model import structured_review_view
from tools.cloudops import render_tools_description


SOURCE = prior.common.SOURCE
ACQUISITION = ("native", "direct_fill", "cdea")
STOPPING = ("native", "asrs")


class UnifiedAdvisor(EvidenceAwareAdvisor):
    """Select advice from the same existing discovery pool with either strategy."""

    def __init__(self, base_context, registry, tools, strategy):
        super().__init__(base_context, registry, tools)
        self.strategy = strategy
        self.selections = []

    def choices(self, state):
        if self.strategy == "native":
            return None, [], []
        question, checks, references = super().choices(state)
        if scheduling_scope(state):
            checks = [item for item in checks if not (item.tool == "GetResources"
                      and resource_type(item.arguments) == "deployments"
                      and not item.arguments.get("name") and not item.arguments.get("label_selector"))]
        if not checks:
            return question, [], references
        branches = tuple(Branch("supports", frozenset({c.signature}), question) for c in checks)
        actions = [Action(c.signature, frozenset({c.signature})) for c in checks]
        chosen = select(Question(question, branches), set(), actions, set(), DEFAULT_TOOL_LIMIT - self.tools.calls, self.strategy)
        self.selections.append({"round": state.current_step+1, "purpose": "advice", "strategy": self.strategy,
                                "checks": [{"id": c.signature, "tool": c.tool, "arguments": c.arguments} for c in checks],
                                "detail": chosen})
        return question, [c for c in checks if c.signature == chosen["selected"]], references


class EvidenceTap(HarnessHooks):
    def __init__(self, ledger, tools):
        self.ledger, self.tools = ledger, tools
        self.events, self.feedback, self.pending = [], None, None

    def after_action(self, state, step):
        if step.action_type == "tool":
            if step.step_id in getattr(self.tools, "reused", {}):
                return replace(step, action_type="internal", action_name="ReuseObservation",
                               action_input={"source_step": self.tools.reused[step.step_id], "requested_tool": step.action_name})
            self.ledger.append(step)
        return step


class CaseBudgetModel(AgentModel):
    @property
    def remaining(self):
        return self.state.max_steps - len(self.model.records)


class UnifiedASRS(PlacementPhaseHooks):
    """Use the selected acquisition policy for automatic placement evidence."""

    def __init__(self, *args, review_model, strategy):
        super().__init__(*args, review_model=review_model, attribution_goal=SNAPSHOT_PLACEMENT)
        self.strategy = strategy

    def after_action(self, state, step):
        output = super().after_action(state, step)
        if output.action_type != "submit" or output.error or not self.events:
            return output
        event = self.events[-1]
        if not event.get("unified_followups") or event.get("decision") != "accept":
            return output
        proof = event["scope_finding"]
        details = proof["details"]
        request = memory_request_lower_bound(self.ledger.raw(proof["refs"][0]))
        if balances := details.get("remaining_bytes"):
            values = ", ".join(f"{node} has {amount} bytes" for node, amount in sorted(balances.items()))
            reason = f"Pending Pod {details['pod']} requests at least {request} bytes. The observed eligible nodes' request balances are {values}."
        else:
            reason = f"Pending Pod {details['pod']} requests at least {request} bytes, more than the allocatable limits of the recorded placement scope."
        payload = output.action_input | {"key_evidence_summary": reason}
        require(OutputParser().validate_submit_payload(payload) is None, "A grounded summary changed the valid submit format")
        event["submitted_evidence_summary"] = reason
        return replace(output, action_input=payload, final_answer=json.dumps(payload, ensure_ascii=False))

    def follow_placement(self, candidate, event):
        if self.strategy == "native" or candidate["root_cause"] != MEMORY:
            return
        finding = self.scope_assessor(self.ledger, candidate)
        if finding.details.get("suggested_tool") == "GetClusterConfiguration":
            pod_ref, = finding.refs
            pod = next(p for ref, p in self.ledger.facts("pod") if ref == pod_ref)
            events = pod["scheduler_events"]
            if (memory_request_lower_bound(self.ledger.raw(pod_ref)) and all(e == events[-1] for e in events)
                    and "insufficient memory" in " ".join(events[-1]["restrictions"]).casefold()):
                checks = {"node_inventory": {"tool": "GetClusterConfiguration", "arguments": {}, "basis": pod_ref,
                          "supports": "The inventory identifies allocatable memory for the potentially eligible nodes.",
                          "challenges": "The inventory is unavailable or disagrees with the recorded placement event."}}
                self.follow_check(checks, "Read the placement inventory.", event)
        while True:
            finding = self.scope_assessor(self.ledger, candidate)
            nodes = finding.details.get("next_node_candidates")
            if not nodes:
                return
            checks = {node: {"tool": "DescribeResource", "arguments": {"resource_type": "nodes", "name": node,
                       "namespace": self.ledger.namespace}, "basis": finding.details["node_inventory_ref"],
                       "supports": "The observed nominal request balance falls below the Pod request lower bound.",
                       "challenges": "The node cannot be excluded under the observed Pod request lower bound."} for node in nodes}
            if not self.follow_check(checks, "Check the memory request balances of the remaining eligible nodes.", event):
                return

    def follow_check(self, checks, question, event):
        remaining = self.tool_limit - self.tools.calls
        if not checks or len(checks) > remaining:
            return False
        _, available = select_check(list(checks.values()), self.ledger, self.registry)
        if len(available) != len(checks):
            return False
        slots = frozenset(checks)
        branches = (Branch("supports", slots, question),)
        actions = [Action(key, frozenset({key})) for key in checks]
        decision = select(Question(question, branches), set(), actions, set(), remaining, self.strategy)
        chosen = checks.get(decision["selected"])
        if not chosen:
            return False
        response = self.tools.execute(chosen["tool"], chosen["arguments"])
        ref = min((0, *(e["step"] for e in self.ledger.entries)))-1
        record = StepRecord(ref, "", "", action_type="tool", action_name=chosen["tool"], action_input=chosen["arguments"],
                            observation=response.get("observation"), error=response.get("error"))
        self.ledger.append(record)
        event.setdefault("unified_followups", []).append(
            {"strategy": self.strategy, "selection": decision, "action": chosen,
             "evidence": self.ledger.entries[-1], "observation": record.observation})
        return True


def dispatch(case, output, acquisition, stopping, sdk, *, model_limit=DEFAULT_MODEL_LIMIT, tool_limit=DEFAULT_TOOL_LIMIT):
    require(acquisition in ACQUISITION and stopping in STOPPING, "Unsupported run configuration")
    require(0 < model_limit <= DEFAULT_MODEL_LIMIT and 0 < tool_limit <= DEFAULT_TOOL_LIMIT, "Invalid model or tool cap")
    output.mkdir(parents=True, exist_ok=False)
    snap = Snapshot(SOURCE, case)
    skills = SymptomDagRegistry.load(SOURCE / "agents/cloudops_skill_agent/harness/skills/boutique")
    question = (f"The Kubernetes environment in namespace {snap.namespace} is experiencing a fault. "
                f"A high-level symptom has been reported: '{snap.public['query']}'. Diagnose the root cause of this incident.")
    state = CaseState("case", "boutique", question, max_steps=model_limit, metadata={"namespace": snap.namespace})
    parser = OutputParser()
    desc = render_tools_description(snap.registry)
    base_context = ContextBuilder.from_system_prompt(desc, skills, build_expected_output("boutique"))
    ledger = EvidenceLedger(snap.namespace)
    backend = ToolExecutor(snap.registry)
    query_calls = []

    def execute(tool, args):
        if len(query_calls) >= tool_limit:
            state.finished = True
            state.stop_reason = "max_steps"
            return {"success": False, "error": "Configured tool cap reached", "observation": None}
        response = backend.execute(tool, args)
        query_calls.append({"tool": tool, "arguments": args, "observation_sha256": sha((response.get("observation") or "").encode()),
                            "error": response.get("error")})
        return response

    view = SimpleNamespace(execute=execute)
    tools = NativeTools(view, state) if acquisition == stopping == "native" else SnapshotTools(view, state, ledger, snap.registry)
    model = BudgetModel(sdk, state, output / "model.jsonl")
    agent = CaseBudgetModel(model, state)
    if stopping == "asrs":
        hooks = UnifiedASRS(ledger, tools, agent, snap.registry, desc, review_model=structured_review_view(model),
                            strategy=acquisition)
        hooks.tool_limit = tool_limit
        hooks.repair_used = True
    else:
        hooks = EvidenceTap(ledger, tools)
    plain = acquisition == "native" and stopping == "native"
    context = base_context
    advisor = None
    if not plain:
        context = ClaimContext(base_context, snap.registry, tools, hooks)
        advisor = UnifiedAdvisor(SimpleNamespace(build=lambda _: context.native_prompt), snap.registry, tools, acquisition)
        context.advisor = advisor
    CloudOpsHarness(context, agent, parser, tools, NativeCapture(), skills, hooks=hooks).run_case(state)
    finished = state.to_dict()
    for step in finished["steps"]:
        step["prompt_sha256"] = sha(step.pop("prompt").encode())
    status = "accept" if state.stop_reason == "submit" else (state.stop_reason or "max_steps")
    kwargs = {"accepted_payload": json.loads(state.final_answer), "validate_submit": parser.validate_submit_payload} if status == "accept" else {}
    trace = record_decision(finished, "abstain" if status == "run_failure" else status, **kwargs)
    if status == "run_failure":
        trace.update(decision=status, stop_reason=status)
    save(output / "trace.json", trace)
    save(output / "ledger.json", {"entries": ledger.entries})
    save(output / "queries.json", query_calls)
    save(output / "reviews.json", hooks.events)
    advice = advisor.records if advisor else []
    decisions = advisor.selections if advisor else []
    save(output / "advice.json", {"recommendations": advice, "selections": decisions})
    readout, _ = extract_final_answer_payload(read_agent_case_for_evaluation(output / "trace.json"))
    require(bool(readout) == (status == "accept"), "Runtime status and official reader disagree")
    require(len(query_calls) <= tool_limit and len(model.records) <= model_limit, "Budget exceeded")
    steps = {step["step_id"]: step for step in trace["steps"] if step["action_type"] == "tool"}
    suggested = [row for row in advice if row["recommended"]]
    followed = 0
    for row in suggested:
        step = steps.get(row["round"])
        item = row["recommended"]
        followed += bool(step and action_key(step["action_name"], step["action_input"]) == action_key(item["tool"], item["arguments"]))
    result = {"case": case, "acquisition": acquisition, "stopping": stopping, "status": status,
              "predictions": (readout or {}).get("top_3_predictions", []), "tools": len(query_calls),
              "model_calls": len(model.records), "model_response_status": dict(Counter(row["status"] for row in model.records)),
              "recommendations": len(suggested), "followed": followed,
              "reviews": sum(len(event.get("review_attempts", ())) for event in hooks.events),
              "automatic_followups": sum(len(e.get("unified_followups", ())) for e in hooks.events),
              "scope_resolutions": dict(Counter(e["scope_resolution"] for e in hooks.events if "scope_resolution" in e))}
    save(output / "result.json", result)
    return result
