import unittest
from cdea_stagnation import HandoffLifecycle, StalledReadFeedback, _handoff_rows
from native_progress import question_key


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.q = dict(goal="compare", window="one", basis_refs=[1],
                      observability=dict(direct_discriminators={"measurement":"no_validated_acquisition_path"}))
        self.life = HandoffLifecycle()
        self.feedback = StalledReadFeedback()
        self.bind()

    def bind(self):
        (key, row), = _handoff_rows([self.q], {question_key(self.q)}, {1}, []).items()
        for k in self.life._record_key(key, row):
            self.life.records[k] = "native_response_gap_not_resolved_by_protocol"

    def check(self, ref, outcome="unavailable", eligible=True):
        reads = [] if not ref else [dict(ref=ref, tool="Read", effect=dict(outcome=outcome))]
        return self.feedback.update(self.life, [self.q], {question_key(self.q)}, {1, ref},
                                    [], reads, eligible=eligible)

    def test_bounded(self):
        self.assertIsNone(self.check(2, "no_tracked_diagnostic_effect"))
        self.assertEqual([r["step"] for r in self.check(3)["checks"]], [2,3])
        self.assertIsNone(self.check(4))
        self.assertIsNone(self.check(5))

    def test_resets(self):
        for ref, outcome, eligible in [(0,"unavailable",True), (-1,"unavailable",True),
                                       (3,"comparison_input_change",True),(3,"unavailable",False)]:
            self.feedback = StalledReadFeedback()
            self.assertIsNone(self.check(2))
            self.assertIsNone(self.check(ref, outcome, eligible))
            self.assertIsNone(self.check(4))

    def test_scope_and_delivery(self):
        self.assertIsNone(self.check(2))
        self.q["window"] = "two"
        self.assertIsNone(self.check(3))
        self.bind()
        self.assertIsNone(self.check(4))
        self.assertTrue(self.check(5))
