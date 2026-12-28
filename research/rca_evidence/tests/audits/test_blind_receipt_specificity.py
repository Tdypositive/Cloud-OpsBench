from fractions import Fraction
import unittest

from blind_receipt_specificity import ReceiptAudit
from test_blind_event_binding import before


class ReceiptSpecificity(unittest.TestCase):
    def setUp(self):
        def build(body):
            ids = {r["step"] for r in body["observations"]}
            groups = {("a", "b")} if 0 in ids or {1, 2} <= ids else set()
            if 2 in ids:
                groups.add(("b", "c"))
            return groups, "other" if ids == {2} else "focus"
        self.trial = ReceiptAudit(before(3), build)

    def grade(self, indexes, group="ab", cap=3):
        return self.trial.score(dict(members=list(group), sources=[self.trial.ids[i] for i in indexes]), cap)

    def test_group_and_target(self):
        self.assertEqual(self.grade([0], "ba"), "shortest")
        self.assertEqual(self.grade([0], "bc"), "unsupported")
        self.assertEqual(self.grade([2], "bc"), "unsupported")
        self.assertEqual(self.grade([0, 2], "bc"), "shortest")

    def test_redundancy_vs_other_minimal_path(self):
        self.assertEqual(self.grade([0, 1]), "redundant")
        self.assertEqual(self.grade([1, 2]), "irreducible_longer")
        self.assertEqual(self.grade([0, 1, 2], cap=2), "over_limit")

    def test_no_imputation(self):
        self.assertEqual(self.grade([0, 0]), "invalid")
        self.assertEqual(self.trial.score(None, 3), "unknown")
        self.assertEqual(self.trial.score(dict(members=["a","b"], sources=["t"]), 3), "unsupported")

    def test_filling_positions(self):
        self.assertEqual(self.trial.fill(("a", "b"), 1)["sufficient"], Fraction(1, 3))
        self.assertEqual(self.trial.fill(("a", "b"), 2)["redundant"], Fraction(2, 3))
        self.assertEqual(self.trial.fill(("a", "b"), 5)["shortest"], 0)
