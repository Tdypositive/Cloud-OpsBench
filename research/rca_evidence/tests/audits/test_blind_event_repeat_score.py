"""Synthetic, score-only crossover checks."""
import unittest

from blind_event_repeat_score import crossover, digest

A = ("selected",dict(root_cause="a",fault_object="x"),False)
B = ("selected",dict(root_cause="b",fault_object="x"),False)
EMPTY = ("abstain",None,False)


def analyze(first, second, reverse=True):
    panel = [dict(prompts=["left","right"],case=["fixture",0])]
    keys = [digest(p) for p in panel[0]["prompts"]]
    bank = list(zip(keys,panel[0]["prompts"]))
    answers = [dict(zip(keys,a)) for a in (first,second)]
    return crossover(panel,[bank,bank[::-1] if reverse else bank],answers,
                     lambda case,p: p["root_cause"]=="b")


class CrossTest(unittest.TestCase):
    def test_first_wins(self):
        s = analyze([B,A],[A,B])
        self.assertEqual(s["case_weighted"]["complete"],0)
        self.assertEqual(s["case_weighted"]["first_minus_second"],1)
        self.assertEqual(s["reproducibility"]["loss_to_gain"],1)
        self.assertEqual(s["comparisons"]["same_input"]["changed"],2)

    def test_consistent_help(self):
        s = analyze([A,B],[A,B])
        self.assertEqual(s["case_weighted"]["complete"],1)
        self.assertEqual(s["case_weighted"]["first_minus_second"],0)
        self.assertEqual(s["comparisons"]["same_input"]["same"],2)
        self.assertEqual(s["reproducibility"]["gain_to_gain"],1)

    def test_unknown_keeps_known_scores(self):
        s = analyze([A,B],[B])
        self.assertEqual(s["reproducibility"]["incomplete"],1)
        self.assertEqual(s["case_weighted"]["lower"],0)
        self.assertEqual(s["case_weighted"]["upper"],.5)
        self.assertEqual(s["cases"]["complete"],0)

    def test_changed_but_wrong(self):
        s = analyze([A,EMPTY],[EMPTY,A])
        self.assertEqual(s["comparisons"]["same_input"]["changed"],2)
        self.assertEqual(s["comparisons"]["same_input"]["accuracy_flips"],0)

    def test_same_order_rejected(self):
        with self.assertRaises(ValueError):
            analyze([A,B],[A,B],False)


if __name__ == "__main__":
    unittest.main()
