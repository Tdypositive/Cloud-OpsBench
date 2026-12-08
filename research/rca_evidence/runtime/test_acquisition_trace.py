"""No-model checks for same-pool policy comparison instrumentation."""
import unittest
from types import SimpleNamespace

from cdea import Action, Branch, Question, select, advice_decision
from acquisition_trace import decision_counts, collect, aggregate, advice_adoption


class AcquisitionTraceTest(unittest.TestCase):
    def plans(self):
        actions = [Action("short", frozenset({"s"})),
                   Action("wide", frozenset({"a", "b"})),
                   Action("finish", frozenset({"c"}), frozenset({"a", "b"}))]
        q = Question("fixture", (Branch("supports", frozenset({"s"}), ""),
                                 Branch("challenges", frozenset({"a", "b", "c"}), "")))
        return [select(q, set(), actions, set(), 2, strategy) for strategy in ("cdea", "direct_fill")]

    def test_distinct_rankings_without_extra_reads(self):
        cdea, fill = self.plans()
        self.assertEqual(cdea["selected"], "short")
        self.assertEqual(fill["selected"], "wide")
        self.assertEqual(cdea["policy_comparison"], fill["policy_comparison"])
        self.assertEqual(cdea["policy_comparison"]["status"], "different")
        # Both actions have the same common feasibility guard. A branch
        # may still be completed by a different later action.
        self.assertEqual(cdea["policy_comparison"]["cdea_nominal_calls"], 1)
        self.assertEqual(cdea["policy_comparison"]["direct_fill_nominal_calls"], 2)
        self.assertEqual(decision_counts([cdea, fill])["different_cdea_shorter_nominal"], 2)

    def test_flat_advisor_and_no_budget(self):
        checks = [SimpleNamespace(signature="z"), SimpleNamespace(signature="a")]
        same = advice_decision("fixture", checks, 1)
        blocked = advice_decision("fixture", checks, 0)
        self.assertEqual(same["selected"], "a")
        self.assertEqual(same["policy_comparison"]["status"], "same")
        self.assertEqual(blocked["policy_comparison"]["status"], "no_feasible_action")
        self.assertEqual(decision_counts([same, blocked]), {
            "plans": 2, "same": 1, "no_feasible_action": 1})

    def test_full_plan_history_not_double_counted(self):
        a, b = self.plans()
        record = collect([{"decision": a}], [{"runtime_plan": b, "runtime_plans": [a, b]}])
        self.assertEqual(record["advisor"]["plans"], 1)
        self.assertEqual(record["snapshot_planner"]["plans"], 2)
        self.assertEqual(record["legacy_last_plan_only_events"], 0)
        report = aggregate([{"acquisition_trace": record}, {}])
        self.assertEqual(report["snapshot_planner"]["different_fraction"], 1)
        self.assertEqual(report["snapshot_planner"]["runs_with_difference"], 1)
        self.assertEqual(report["runs_without_trace"], 1)

    def test_legacy_and_missing_logs_are_not_zero_difference(self):
        record = collect(None, [{"runtime_plan": {"selected": "a"}}])
        report = aggregate([{"acquisition_trace": record}])
        self.assertEqual(report["snapshot_planner"]["counts"]["unrecorded_comparison"], 1)
        self.assertIsNone(report["snapshot_planner"]["different_fraction"])
        self.assertEqual(report["legacy_last_plan_only_events"], 1)
        self.assertEqual(report["runs_without_advice_file"], 1)

    def test_advice_adoption_matches_actual_round_and_known_alias_only(self):
        args = {"resource_type":"pod","namespace":"demo","name":"pod-a"}
        offered = [{"round":i,"recommended":{"tool":"DescribeResource","arguments":args}} for i in (1,2,3,4,5,5)]
        trace = {"steps":[
            {"step_id":1,"action_type":"tool","action_name":"DescribeResource","action_input":args},
            {"step_id":2,"action_type":"tool","action_name":"DescribeResource","action_input":args | {"resource_type":"pods"}},
            {"step_id":3,"action_type":"tool","action_name":"DescribeResource","action_input":args | {"name":"other"}},
            {"step_id":4,"action_type":"submit"},
            {"step_id":5,"action_type":"tool","action_name":"DescribeResource","action_input":args}]}
        self.assertEqual(advice_adoption(offered,trace),{
            "recommendations":6,"exact_next_action_match":1,"known_alias_next_action_match":1,
            "different_next_tool_action":1,"non_tool_next_action":1,"unmatched_or_ambiguous_round":2})
        self.assertEqual(collect([], [{"strict_followups":[{"status":"read"}]}], trace)["strict_automatic_read_statuses"],
                         {"read":1})

    def test_inconsistent_selected_action_is_rejected(self):
        a, _ = self.plans()
        with self.assertRaises(ValueError):
            decision_counts([dict(a, selected="wrong")])


    def test_quality_summary_contains_only_counts(self):
        old,_=self.plans()
        evaluated=dict(old,quality_priority={"status":"evaluated","changed_selection":True,
            "legacy_selection":"private-action","scores":{"private-action":[0,0,0,0]}})
        limited=dict(old,quality_priority={"status":"search_limited","legacy_selection":"private-action"})
        counts=decision_counts([evaluated,limited])
        self.assertEqual(counts["quality_evaluated"],1)
        self.assertEqual(counts["quality_changed_legacy_selection"],1)
        self.assertEqual(counts["quality_search_limited"],1)
        self.assertNotIn("private-action",str(counts))


if __name__ == "__main__":
    unittest.main()
