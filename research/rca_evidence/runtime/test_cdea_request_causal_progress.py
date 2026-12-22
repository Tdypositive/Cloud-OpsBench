"""Keep request diagnostic progress separate from using one acquisition channel."""
import json
from types import SimpleNamespace
import unittest

from cdea_diagnostic_goals import diagnostic_questions, incident_log_offers
from cdea_online_state import MARKER, OnlineLedger
from native_progress import NO_PROGRESS_INTERVAL, NativeProgress, question_key
from performance_context_sources import log_context
import test_cdea_diagnostic_goals as fixtures

add = fixtures.add


class RequestCausalProgressTests(unittest.TestCase):
    def setUp(self):
        prefix = fixtures.DiagnosticGoalsTests().incident()
        self.ledger = OnlineLedger(prefix.namespace)
        for e in prefix.entries:
            add(self.ledger, e["tool"], e["args"], prefix.raw(e["step"]))
        self.q = next(q for q in diagnostic_questions(self.ledger)
                      if q["goal"] == "request_effect_association")
        self.key = question_key(self.q)
        self.acq = SimpleNamespace(
            ledger=self.ledger, registry={}, _evaluated_local=lambda: self.ledger.evaluated,
            tools=SimpleNamespace(remaining=50), material_frontier=lambda: self.frontier,
            recovery_frontier=lambda: "")
        self.frontier = {"admitted_options": [], "conditional_comparison_option": None}
        self.progress = NativeProgress()
        self.progress.question_guidance(0, self.acq)
        for step in range(1, NO_PROGRESS_INTERVAL + 1):
            add(self.ledger, "GetSourceCode", {"app_name": "unrelated", "file_path": f"{step}.go"}, "package context")
            self.progress.question_guidance(step, self.acq)
        self.assertIn(self.key, self.progress.stalled_questions())
        self.step = NO_PROGRESS_INTERVAL + 1

    def extend(self, raw, *, service=None, namespace=None, error=None):
        add(self.ledger, "GetErrorLogs",
            {"service_name": service or self.q["entry"], "namespace": namespace or self.ledger.namespace},
            raw, error=error)
        return self.progress.question_guidance(self.step, self.acq)

    def diagnostic_state(self, *, respond=True):
        step = self.step + 1
        prompt = self.ledger.project(self.acq, 100, self.progress.stalled_questions(), request_step=step)
        self.assertIn(MARKER, prompt)
        summary = json.loads(prompt.split(MARKER, 1)[1].splitlines()[0])
        if respond:
            self.ledger.handoff_lifecycle.bind_prompt(step, prompt)
            self.ledger.handoff_lifecycle.observe(SimpleNamespace(step_id=step, prompt=prompt, action_type="tool"))
        self.step = step
        return summary

    def target_present(self, summary):
        return any(row["scope"].get("goal") == self.q["goal"] and
                   row["scope"].get("entry") == self.q["entry"] and
                   row["scope"].get("target") == self.q["target"]
                   for row in summary.get("synthesis_handoff", {}).get("comparisons", ()))

    def assert_unchanged_association(self, status):
        q = next(q for q in diagnostic_questions(self.ledger) if question_key(q) == self.key)
        self.assertEqual(q["log_input_status"], status)
        # An unavailable channel should not be requested again. No inference
        # that the incident executed the statically possible dependency path.
        self.assertFalse(incident_log_offers(self.ledger))
        self.assertEqual(q["scope"], "possible_dependency_path_not_executed_request")
        self.assertIn(self.key, self.progress.stalled_questions())

    def test_same_scope_absent_channel_retains_stall_and_one_synthesis(self):
        legacy = self.extend(f"No error logs found for {self.q['entry']} in {self.ledger.namespace} namespace.")
        self.assertNotIn(self.q["goal"], legacy)
        self.assert_unchanged_association("attempted_unavailable")
        self.assertTrue(self.target_present(self.diagnostic_state()))
        # Extra, previously unseen source is context; it cannot rearm synthesis.
        add(self.ledger, "GetSourceCode", {"app_name": "unrelated", "file_path": "fresh.go"}, "package context")
        self.progress.question_guidance(self.step, self.acq)
        self.assertFalse(self.target_present(self.diagnostic_state()))
        self.assertEqual(self.acq.tools.remaining, 50)

    def test_same_scope_failed_channel_retains_stall_without_retry(self):
        self.extend("Error: Error logs for the specified service are not available.", error="failed")
        self.assert_unchanged_association("attempted_unavailable")
        self.assertTrue(self.target_present(self.diagnostic_state()))

    def test_positive_unbound_log_follows_existing_one_shot_epoch(self):
        # The local structured parser recognizes a positive RPC indication.
        # Its timestamp alone does not bind this sample to the actual request.
        raw = json.dumps({"total_log_count": 1, "total_errors": 1, "patterns": [
            {"count": 1, "sample": '2020-01-01T00:00:00Z {"level":"error","message":"rpc error: deadline exceeded"}'}
        ]})
        self.assertEqual(log_context(raw, summary=True)["signals"], ["rpc_deadline"])
        self.assertTrue(self.target_present(self.diagnostic_state()))
        self.extend(raw)
        self.assert_unchanged_association("observed_for_comparison")
        self.assertFalse(self.target_present(self.diagnostic_state()))
        self.assertTrue(all(row["L"] == "unknown" for row in self.ledger.state["V"].values()))

    def test_other_scope_does_not_consume_this_channel_or_retire_scope(self):
        self.extend("Other namespace context", namespace="other")
        self.assertTrue(incident_log_offers(self.ledger))
        self.assertIn(self.key, self.progress.stalled_questions())
        self.assertTrue(self.target_present(self.diagnostic_state()))

    def test_exhausted_input_goal_still_retires_independently(self):
        entry_q = next(q for q in diagnostic_questions(self.ledger)
                       if q["goal"] == "request_entry_error_context")
        entry_key = question_key(entry_q)
        self.assertIn(entry_key, self.progress.stalled_questions())
        self.extend("Error: Error logs for the specified service are not available.", error="failed")
        self.assertNotIn(entry_key, self.progress.stalled_questions())
        summary = self.diagnostic_state()
        self.assertTrue(self.target_present(summary))
        self.assertFalse(any(row["scope"].get("goal") == "request_entry_error_context"
                             for row in summary["synthesis_handoff"]["comparisons"]))

    def test_positive_entry_only_log_keeps_acquisition_only_behavior(self):
        ledger = OnlineLedger("independent-scope")
        add(ledger, "GetAlerts", {}, fixtures.alert("front"))
        acq = SimpleNamespace(ledger=ledger, registry={}, _evaluated_local=lambda: ledger.evaluated,
                              tools=SimpleNamespace(remaining=50))
        progress = NativeProgress()
        progress.question_guidance(0, acq)
        progress.question_guidance(NO_PROGRESS_INTERVAL, acq)
        q, = diagnostic_questions(ledger)
        self.assertEqual(q["goal"], "request_entry_error_context")
        self.assertEqual(progress.stalled_questions(), {question_key(q)})
        row = {"total_log_count": 1, "total_errors": 1, "patterns": [
            {"count": 1, "sample": '{"level":"error","message":"rpc error: deadline exceeded"}'}
        ]}
        add(ledger,"GetErrorLogs",{"namespace":ledger.namespace,"service_name":"front"},json.dumps(row))
        progress.question_guidance(NO_PROGRESS_INTERVAL + 1, acq)
        self.assertFalse(progress.stalled_questions())
        ledger.project(acq, 100, progress.stalled_questions(), request_step=NO_PROGRESS_INTERVAL+2)
        self.assertEqual(ledger.frames[-1]["mode"], "monitor")
        self.assertFalse(ledger.frames[-1]["synthesis_handoff"])

    def test_admissible_comparison_precedes_synthesis(self):
        self.extend("Error: Error logs for the specified service are not available.", error="failed")
        self.assert_unchanged_association("attempted_unavailable")
        self.frontier["admitted_options"] = [{"fixture": "already admitted elsewhere"}]
        summary = self.diagnostic_state()
        self.assertEqual(summary["mode"], "material_offer")
        self.assertFalse(self.target_present(summary))
        self.frontier["admitted_options"].clear()
        self.assertEqual(self.ledger.frames[-1]["mode"], "material_offer")
        self.assertTrue(self.target_present(self.diagnostic_state()))


if __name__ == "__main__":
    unittest.main()
