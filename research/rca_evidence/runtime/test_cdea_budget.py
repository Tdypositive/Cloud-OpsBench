"""Dependency reachability is invariant to the execution limit."""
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
                    self.assertEqual(result, select(q, set(known), actions, set(attempted), 0, strategy))

    def test_longer_chain_remains_reachable(self):
        actions = [act("a", ["x"]), act("b", ["y"], ["x"]), act("c", ["goal"], ["y"])]
        self.check_both(question(["goal"]), actions, 2, "a")
        self.check_both(question(["goal"]), actions, 3, "a")

    def test_each_policy_preserves_its_objective_when_one_call_remains(self):
        actions = [act("a_partial", ["a", "b", "c"]), act("z_complete", ["d"])]
        q = question(["a", "b", "c", "e"], ["d"])
        actions.append(act("e", ["e"]))
        for quota in (0, 1, 2, 10):
            self.assertEqual(select(q, set(), actions, set(), quota, "cdea")["selected"], "z_complete")
            self.assertEqual(select(q, set(), actions, set(), quota, "direct_fill")["selected"], "a_partial")

    def test_alternative_feasible_first_action(self):
        actions = [act("a_decoy", ["p"]), act("b", ["q"]), act("c", ["g"], ["q"]),
                   act("d", ["r"], ["p"]), act("e", ["g"], ["r"])]
        # Both first actions can contribute; neither path is pruned for cost.
        for strategy in ("cdea", "direct_fill"):
            plan = select(question(["g"]), set(), actions, set(), 2, strategy)
            self.assertEqual(plan, select(question(["g"]), set(), actions, set(), 0, strategy))
            self.assertEqual(plan["policy_comparison"]["feasible_actions"], 2)
            self.assertIn(plan["selected"], {"a_decoy", "b"})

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
