"""Provider-free proof of the gate/dispatch boundary on the actual ASRS hook."""
from dataclasses import replace
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from asrs import snapshot_hooks
from asrs_decision import Candidate, Finding
from asrs_runtime_audit import summarize_events
from native_treatment import ChargedNativeTools
import test_snapshot_read_plan as fixtures


class ExecutionSeparation(unittest.TestCase):
    def submit(self, tools, models, *, resolved=False):
        # Synthetic validator inputs; real read admission, graded decision,
        # stop transition, hook dispatch and tool accounting.
        fixture = fixtures.SnapshotPlanTest()
        fixture.setUp()
        ledger = fixture.ledger
        positive = Finding(positive=frozenset({1}))
        lead = dict(id=1, root_cause="mechanism", fault_object="node/node-a")
        full = Candidate("mechanism@node/node-a", "snapshot", positive, positive, positive, positive)
        missing = replace(full, mechanism=Finding(), exclusion=Finding())
        packet = NS(lead=1, candidates={1: lead})
        step = NS(step_id=2, action_type="submit", error=None, action_input=lead)
        state = NS(metadata={}, stop_reason=None)
        engine = NS(component=NS(load_rules=lambda: {}, ComponentASRS=object))
        executor = Mock()
        executor.execute.return_value = dict(observation="synthetic", error=None)
        charged = ChargedNativeTools(executor, tools)
        def validate(*args, **kwargs):
            if resolved or len(ledger.entries) > 1:
                return [(full, {})]
            return [(missing, dict(next_checks=[fixture.offer("node-a")], next_check_obligations=["M"]))]
        def hold(state, step, event, status, reason):
            event.update(decision=status, reason=reason)
        def append(ledger, tool, args, observation, error):
            ledger.entries.append(dict(step=-1, tool=tool, args=args, status="observed"))
        modules = {
            "harness.hooks": NS(HarnessHooks=object),
            "numbered_integration": NS(NumberedReviewHooks=object),
            "numbered_review": NS(ReviewPacket=NS(from_draft=lambda *args: packet)),
            "claim_integration": NS(ClaimHooks=NS(hold=hold)),
            "shared_gap_loop": NS(append_observation=append),
            "diagnostic_progress": NS(bind_recovery_hook=lambda cls: cls),
        }
        with patch.dict(sys.modules, modules), patch("asrs_snapshot.evaluate_snapshot_candidates", validate):
            factory = snapshot_hooks(engine, observable=True, semantic_assisted=True, native_isolation=True,
                                     best_effort=True, adaptive_review=True)
            hook = factory(ledger, charged, NS(remaining=models), fixture.registry, "",
                           settings=NS(goal="snapshot", acquisition="cdea"), review_model=None)
            hook.request_review = Mock(side_effect=AssertionError("Unexpected model dispatch"))
            submitted = hook.after_action(state, step)
            hook.request_review.assert_not_called()
        event, = hook.events
        self.assertNotIn("asrs_error", event)
        self.assertEqual(submitted is step, event["decision"] == "accept")
        self.assertEqual(charged.calls, executor.execute.call_count)
        self.assertEqual(len(ledger.entries), 1 + charged.calls)
        return event, charged.calls

    def test_tool_limit_keeps_plan_and_acquires_no_receipt(self):
        denied, calls = self.submit(0, 4)
        allowed, _ = self.submit(1, 4)
        self.assertEqual(calls, 0)
        self.assertEqual(denied["runtime_plan"], allowed["runtime_plans"][0])
        self.assertEqual(denied["planned_asrs_decision"], allowed["strict_followups"][0]["decision_before"])
        self.assertEqual(denied["planned_asrs_decision"]["decision"], "continue")
        self.assertEqual(denied["stop_transitions"][-1]["action"], "read")
        self.assertEqual(denied["decision"], "max_steps")
        self.assertNotIn("receipt", denied["strict_followups"][0])
        limit = summarize_events([denied])["last_review"]["execution_limit"]
        self.assertEqual((limit["resource"], limit["planned_action"]), ("tools", "read"))

    def test_stale_draft_always_requires_redraft_even_if_no_model_call_left(self):
        denied, calls = self.submit(1, 0)
        allowed, _ = self.submit(1, 1)
        self.assertEqual(calls, 1)
        self.assertEqual(allowed["decision"], "continue")
        self.assertEqual(denied["stop_transitions"], allowed["stop_transitions"])
        self.assertEqual(denied["planned_asrs_decision"], allowed["asrs_decision"])
        self.assertEqual(denied["decision"], "max_steps")
        self.assertEqual(denied["execution_limit"]["planned_action"], "redraft")
        self.assertFalse(denied["execution_limit"]["native_acceptance_authorized"])

    def test_complete_fresh_program_proof_can_submit_without_dispatch(self):
        event, calls = self.submit(0, 0, resolved=True)
        self.assertEqual(calls, 0)
        self.assertEqual(event["decision"], "accept")
        self.assertEqual(event["stop_transitions"][-1]["reason"], "program_verified_no_review")
        self.assertNotIn("execution_limit", event)
