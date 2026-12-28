"""Regression for unreachable producer contamination in backward dependencies."""
import unittest

from cdea import Action, Branch, Question, choose, select


class ReachabilityTest(unittest.TestCase):
    def setUp(self):
        self.actions = [
            Action("a_decoy", frozenset({"decoy"})),
            Action("b_discover", frozenset({"object"})),
            Action("c_valid", frozenset({"goal"}), frozenset({"object"})),
            Action("d_impossible", frozenset({"goal"}), frozenset({"decoy", "unavailable"})),
        ]
        self.question = Question("Verify goal", (Branch("support", frozenset({"goal"}), "support"),))

    def test_choose_ignores_unreachable_producer(self):
        self.assertEqual(choose(set(), [("support", frozenset({"goal"}))], self.actions, set(), 2, "cdea"), "b_discover")

    def test_select_ignores_unreachable_producer_for_both_strategies(self):
        for strategy in ("cdea", "direct_fill"):
            with self.subTest(strategy=strategy):
                self.assertEqual(select(self.question, set(), self.actions, set(), 2, strategy)["selected"], "b_discover")

    def test_valid_dependency_still_available(self):
        for strategy in ("cdea", "direct_fill"):
            with self.subTest(strategy=strategy):
                self.assertEqual(select(self.question, {"object"}, self.actions, {"b_discover"}, 1, strategy)["selected"], "c_valid")

    def test_unreachable_not_exhausted_returns_no_selection(self):
        for strategy in ("cdea", "direct_fill"):
            with self.subTest(strategy=strategy):
                self.assertIsNone(select(self.question, set(), self.actions, {"b_discover"}, 2, strategy)["selected"])
                self.assertEqual(select(self.question, set(), self.actions, set(), 0, strategy)["selected"], "b_discover")


if __name__ == "__main__":
    unittest.main()
