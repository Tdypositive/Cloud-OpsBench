"""Offline native ASRS: failures in a rival review are not negative evidence."""
import json
import sys
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

import asrs
import semantic_shadow as ss
import test_asrs_competitive_revision as fixtures


class CompetitiveExecution(unittest.TestCase):
    def submit(self, case):
        f = fixtures.CompetitiveRevisionTest()
        f.setUp()
        ledger = f.fixture.fixture(full=False)[0] if case == "absent" else f.ledger
        key = f.choose()[3]["packet_id"]
        lead = dict(id=1, root_cause="pod_network_delay", fault_object="app/app")
        packet = NS(lead=1, candidates={1: lead})
        step = NS(step_id=6, action_type="submit", error=None, action_input=lead.copy())
        state = NS(metadata={}, stop_reason=None, max_steps=6)
        engine = NS(component=NS(load_rules=lambda: {}, ComponentASRS=object))
        tools = NS(remaining=6, calls=0, execute=Mock(side_effect=AssertionError("tool")))
        journal = NS(name="model.jsonl", read_text=lambda **kw: "")
        model = NS(state=state, control=False, records=[], journal=journal)

        def request(prompt, packet_id, limit):
            self.assertEqual(packet_id, key)
            self.assertFalse(model.records, "blind retry")
            row = dict(status="received", round=1, finish_reason="stop", text="{}")
            if case == "truncated":
                row.update(finish_reason="length", text='{"verdict":"resource_pressure_more_supported",')
            elif case in ("provider", "stopped"):
                row.update(status="failed", text=None)
                if case == "stopped":
                    state.stop_reason = "run_failure"
            elif case in ("positive", "unknown"):
                ans = f.fixture.answer(f.choose()[3])
                if case == "unknown":
                    ans["verdict"] = "undetermined"
                row["text"] = json.dumps(ans)
            model.records.append(row)
            return row

        model.request_semantic = request
        def hold(state, step, event, status, reason):
            event.update(decision=status, reason=reason)
        modules = {
            "harness.hooks": NS(HarnessHooks=object),
            "numbered_integration": NS(NumberedReviewHooks=object),
            "numbered_review": NS(ReviewPacket=NS(from_draft=lambda *args: packet)),
            "claim_integration": NS(ClaimHooks=NS(hold=hold)),
            "shared_gap_loop": NS(append_observation=Mock(side_effect=AssertionError("receipt"))),
            "diagnostic_progress": NS(bind_recovery_hook=lambda cls: cls),
        }
        with patch.dict(sys.modules, modules), ss.semantic_shadow():
            ss.bind_model(model)
            if case == "unresolved":
                ss._ACTIVE.get()["cache"][key] = dict(status="semantic_review_dispatch_unresolved",
                    packet_id=key, native_acceptance_authorized=False, model_calls=0)
            factory = asrs.snapshot_hooks(engine, observable=True, semantic_assisted=True,
                native_isolation=True, best_effort=True, adaptive_review=True, joint_review=True,
                bounded_code_review=True, selective_review=True)
            hook = factory(ledger, tools, NS(remaining=6, model=model), {}, "",
                settings=NS(goal="snapshot", acquisition="cdea", review_tokens=16384),
                review_model=NS(model=model))
            hook.request_review = Mock(side_effect=AssertionError("numbered review"))
            self.assertIsNot(hook.after_action(state, step), step)
        event, = hook.events
        self.assertNotIn("asrs_error", event)
        self.assertEqual(event["draft"], lead)
        self.assertEqual(len(model.records), 0 if case in ("absent","unresolved") else 1)
        self.assertNotEqual(event["decision"], "accept")
        self.assertFalse(event["strict_followups"] or event["review_attempts"])
        tools.execute.assert_not_called()
        hook.request_review.assert_not_called()
        return event

    def test_failed_comparison_is_not_a_diagnostic_verdict(self):
        for case, suffix in (("invalid","invalid_response"), ("truncated","incomplete_response"),
                             ("provider","provider_failure"), ("stopped","provider_failure"),
                             ("unresolved","dispatch_unresolved")):
            with self.subTest(case=case):
                e = self.submit(case)
                status = "semantic_review_" + suffix
                outcome = "format_incomplete" if case in ("invalid","truncated") else "run_failure"
                self.assertEqual(e["competitive_comparison"]["assessment"]["status"], status)
                self.assertEqual(e["decision"], outcome)
                self.assertEqual(e["review_phase"], "competitive_review_execution_failed")
                self.assertEqual(e["review_execution_failure"], dict(status=status, outcome=outcome,
                    request_round=None if case=="unresolved" else 1, native_acceptance_authorized=False))
                self.assertEqual(e["asrs_decision"]["terminal_status"], "review_execution_failed")
                self.assertEqual(e["asrs_decision"]["reason"], status)
                self.assertFalse({"native_gap_reachability","native_continuation","competitive_revision"} & e.keys())
                for row in e["asrs_conditions"]:
                    for k in "MLX":
                        self.assertEqual(row["conditions"][k]["verdict"], "unknown")

    def test_valid_comparison_and_missing_input_are_distinct(self):
        for case, phase in (("unknown","deferred_model_directed_investigation"),
                            ("positive","deferred_competitive_revision"),
                            ("absent","skipped_independent_gate_stalled")):
            with self.subTest(case=case):
                e = self.submit(case)
                self.assertNotIn("review_execution_failure", e)
                self.assertEqual(e["review_phase"], phase)
                self.assertEqual(e["decision"], "abstain" if case == "absent" else "continue")
                if case == "absent":
                    self.assertNotIn("competitive_comparison", e)
                else:
                    self.assertEqual(e["competitive_comparison"]["assessment"]["status"],
                                     "structurally_valid_semantic_assessment")
                    self.assertEqual("competitive_revision" in e, case == "positive")


if __name__ == "__main__":
    unittest.main()
