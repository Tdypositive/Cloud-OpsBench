"""Negative controls for the historical pairing audit only."""
import unittest
from archive_review_pairs import classify, reply, coverage


class PairTests(unittest.TestCase):
    def setUp(self):
        self.draft = [dict(fault_object="a", root_cause="x"), dict(fault_object="b", root_cause="x")]
        self.raw = dict(verdict="supported", candidate_id="C2", evidence_ids=["E1.0"])
        self.event = dict(verdict="supported", reviewed_candidate=dict(id="C2", **self.draft[1]),
                          evidence=[dict(id="E1.0", step=1, start=0, end=3, quote="abc")])
        self.steps = [dict(action_type="tool", step_id=1, observation="abcdef")]

    def check(self):
        return classify(self.raw, self.event, self.draft, self.steps)

    def test_alternate(self):
        self.assertEqual(self.check(), ("alternate", 1))

    def test_wrong_object(self):
        self.event["reviewed_candidate"]["fault_object"] = "a"
        self.assertEqual(self.check(), ("bad_binding", None))

    def test_unknown_candidate(self):
        self.raw["candidate_id"] = "C0"
        self.assertEqual(self.check(), ("bad_binding", None))

    def test_unseen_step(self):
        self.steps.clear()
        self.assertEqual(self.check(), ("bad_span", None))

    def test_wrong_quote(self):
        self.event["evidence"][0]["quote"] = "bcd"
        self.assertEqual(self.check(), ("bad_span", None))

    def test_other_reference(self):
        self.raw["evidence_ids"] = ["E2.0"]
        self.assertEqual(self.check(), ("bad_reference", None))

    def test_unconfirmed(self):
        self.raw["verdict"] = "unknown"
        self.assertEqual(self.check(), ("unvalidated", None))
        self.event["verdict"] = "unknown"
        self.assertEqual(self.check(), ("unknown", None))

    def test_incomplete(self):
        self.assertEqual(reply('{"verdict":'), {})

    def test_separate_hits_do_not_establish_pair(self):
        obj = dict(CA=1, FA=0, JRA=0)
        mechanism = dict(CA=0, FA=1, JRA=0)
        self.assertEqual(coverage([obj, mechanism]), "split")
        self.assertEqual(coverage([mechanism, obj]), "split")
        self.assertEqual(coverage([obj]), "object_only")
        self.assertEqual(coverage([mechanism]), "cause_only")
        self.assertEqual(coverage([]), "neither")
        self.assertEqual(coverage([obj, dict(CA=1, FA=1, JRA=1)]), "pair")
