"""The short-lived reminder never submits or changes an evidence finding."""
from types import SimpleNamespace as NS
import unittest

from asrs_bounded import qualified_alternative
from asrs_review_boundary import exact_snapshot
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_workload import PORT
from native_feedback import HeldFeedback, REPAIR_MARKER, FORMAT_MARKER
from test_cdea_manifest_route import fixture, acquisition, step


class QualifiedFeedback(unittest.TestCase):
    def setUp(self):
        e, _, env = fixture()
        with env:
            acquisition(e)
        self.ledger = e.ledger
        draft = dict(root_cause=PORT, fault_object="app/sample")
        rows = evaluate_snapshot_candidates(e.ledger, [draft], None, {}, observable=True)
        alt = qualified_alternative(rows, PORT+"@app/sample", observable=True)
        self.assertTrue(alt)
        self.state = NS(history=[], question="example")
        self.events = [dict(draft=draft, review_phase="deferred_qualified_alternative",
                            asrs_decision=dict(decision="continue", reason="qualified_alternative_requires_fresh_draft"),
                            qualified_redraft_snapshot=exact_snapshot(e.ledger, self.state, [draft, alt]))]
        self.pending = dict(qualified_candidate=alt)
        self.feedback = HeldFeedback()

    def start(self):
        self.feedback.render(self.state, self.ledger, self.events, self.pending)

    def retry(self, error="Action Input is not a valid object"):
        self.state.history.append(NS(action_type="invalid", error=error))
        return self.feedback.render(self.state, self.ledger, self.events, None)

    def test_one_reminder(self):
        self.start()
        original = len(self.ledger.entries)
        text = self.retry()
        self.assertIn(REPAIR_MARKER, text)
        self.assertIn(FORMAT_MARKER, text)
        self.assertIn(self.pending["qualified_candidate"]["root_cause"], text)
        self.assertEqual("", self.retry())
        self.assertEqual(original, len(self.ledger.entries))

    def test_changed_observation(self):
        self.start()
        self.ledger.append(step(20, "GetAlerts", {}, "extra"))
        self.assertEqual("", self.retry())

    def test_changed_raw_even_with_original_digest(self):
        self.start()
        self.ledger.steps[-1].observation = "changed"
        self.assertEqual("", self.retry())

    def test_new_submission(self):
        self.start()
        self.events.append({})
        self.assertEqual("", self.retry())

    def test_replaced_candidate(self):
        self.pending["qualified_candidate"]["fault_object"] = "app/another"
        self.start()
        self.assertEqual("", self.retry())

    def test_transport_error_or_later_failure(self):
        self.start()
        self.assertEqual("", self.retry("ModelRunner error: timeout"))
        self.assertEqual("", self.retry())

    def test_intervening_action(self):
        self.start()
        self.state.history.append(NS(action_type="internal"))
        self.assertEqual("", self.retry())
