"""Tests for paired native snapshot probe reporting."""
import unittest

from benchmark_plan_probe import paired_summary, plan_shape


class ProbeMetricsTest(unittest.TestCase):
    def test_plan_shapes(self):
        for calls, expected in [
            ([], "no_feasible_action"), ([None], "no_feasible_action"),
            ([1, None], "single_feasible_action"), ([1, 1], "all_one_call"),
            ([2, 2], "equal_multicall_distance"), ([1, 2], "multiple_distances"),
        ]:
            with self.subTest(calls=calls):
                self.assertEqual(plan_shape({"nominal_plans": [{"calls": c} for c in calls]}), expected)

    def row(self, policy, actions=(), final=None, budget=4):
        return {"case": "test/example/1", "candidate": "lead", "budget": budget,
                "strategy": policy, "executed": [{"action": {"tool": a}} for a in actions],
                "final_conditions": final}

    def test_pair_outcomes_and_budget_strata(self):
        rows = [self.row("cdea", ["a"], {"B": "supported"}),
                self.row("direct_fill", ["b", "a"], {"B": "unknown"}),
                self.row("cdea", budget=1), self.row("direct_fill", budget=1)]
        summary = paired_summary(rows)
        self.assertEqual(summary["counts"]["pairs"], 2)
        self.assertEqual(summary["counts"]["different_action_sequence"], 1)
        self.assertEqual(summary["counts"]["different_final_conditions"], 1)
        self.assertEqual(summary["counts"]["cdea_fewer_followups"], 1)
        self.assertEqual(summary["counts"]["direct_fill_fewer_followups"], 0)
        self.assertEqual(summary["by_budget"]["1"]["both_no_followups"], 1)

    def test_incomplete_or_duplicate_pair_fails(self):
        with self.assertRaises(ValueError):
            paired_summary([self.row("cdea")])
        with self.assertRaises(ValueError):
            paired_summary([self.row("cdea"), self.row("cdea")])


if __name__ == "__main__":
    unittest.main()
