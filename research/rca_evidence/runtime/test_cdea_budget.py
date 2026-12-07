"""Synthetic regression cases for nominal call-budget feasibility."""
import unittest
from unittest.mock import patch

from cdea import Action, Branch, Question, choose, select


def act(name, outputs, prerequisites=()):
    return Action(name, frozenset(outputs), frozenset(prerequisites))


def question(*goals):
    return Question("verify", tuple(Branch("support", frozenset(g), "") for g in goals))


class BudgetTest(unittest.TestCase):
    def check_both(self, q, actions, budget, expected, known=(), attempted=()):
        for strategy in ("cdea", "direct_fill"):
            with self.subTest(strategy=strategy):
                result = select(q, set(known), actions, set(attempted), budget, strategy)
                self.assertEqual(result["selected"], expected)
                self.assertEqual(choose(set(known), [(b.direction, b.slots) for b in q.branches],
                                        actions, set(attempted), budget, strategy), expected)
                if expected:
                    self.assertLessEqual(result["nominal_calls_to_branch"], budget)

    def test_longer_chain_cannot_fit_budget(self):
        actions = [act("a", ["x"]), act("b", ["y"], ["x"]), act("c", ["goal"], ["y"])]
        self.check_both(question(["goal"]), actions, 2, None)
        self.check_both(question(["goal"]), actions, 3, "a")

    def test_one_call_must_complete_branch(self):
        actions = [act("a_partial", ["a", "b", "c"]), act("z_complete", ["d"])]
        self.check_both(question(["a", "b", "c", "e"], ["d"]),
                        actions + [act("e", ["e"])], 1, "z_complete")

    def test_alternative_feasible_first_action(self):
        actions = [act("a_decoy", ["p"]), act("b", ["q"]), act("c", ["g"], ["q"]),
                   act("d", ["r"], ["p"]), act("e", ["g"], ["r"])]
        self.check_both(question(["g"]), actions, 2, "b")

    def test_cycle_without_seed_and_with_seed(self):
        actions = [act("a", ["x"], ["y"]), act("b", ["y"], ["x"])]
        self.check_both(question(["x", "y"]), actions, 2, None)
        self.check_both(question(["x", "y"]), actions, 1, "b", known=["x"])

    def test_completed_branch_and_attempted_action(self):
        self.check_both(question(["x"]), [act("a", ["x", "y"])], 1, None, known=["x"])
        self.check_both(question(["x"]), [act("a", ["x"])], 1, None, attempted=["a"])

    def test_multi_output_counts_as_one_call(self):
        self.check_both(question(["x", "y"]), [act("a", ["x", "y"])], 1, "a")

    def test_search_limit_is_not_unreachability(self):
        actions = [act("a", ["x"]), act("b", ["y"], ["x"]), act("c", ["z"], ["y"])]
        with patch("cdea.MAX_PLAN_STATES", 1):
            result = select(question(["z"]), set(), actions, set(), 3, "cdea")
        self.assertIsNone(result["selected"])
        self.assertEqual(result["reason"], "nominal_planning_limit")
        self.assertTrue(result["nominal_plans"][0]["search_limited"])

    def test_strategies_remain_distinct(self):
        q = question(["x", "y"], ["z"])
        actions = [act("a", ["x", "y"]), act("b", ["z"]), act("c", ["unused"])]
        # Add a second direction completed by b: CDEA prioritizes directional readiness.
        q = Question(q.text, q.branches + (Branch("refute", frozenset(["z"]), ""),))
        self.assertEqual(select(q, set(), actions, set(), 2, "cdea")["selected"], "b")
        self.assertEqual(select(q, set(), actions, set(), 2, "direct_fill")["selected"], "a")


if __name__ == "__main__":
    unittest.main()
