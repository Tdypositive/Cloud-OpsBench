import unittest
from decimal import Decimal

from asrs_scheduling import (event_counts, quantity, allocatable, request_lower_bound,
                             CORDON, SELECTOR, TAINT, CPU, MEMORY)
from asrs_gaps import Gap, plan
from cdea import Action


class SchedulingParsingTest(unittest.TestCase):
    def test_actual_cpu_and_memory_clauses(self):
        for resource, cause in (("cpu", CPU), ("memory", MEMORY)):
            counts, taints, unknown = event_counts([f"1 node(s) were unschedulable, 3 Insufficient {resource}"])
            self.assertEqual(counts, {CORDON: 1, cause: 3})
            self.assertEqual(taints, [])
            self.assertEqual(unknown, [])

    def test_taint_payload_and_selector_stay_separate(self):
        counts, taints, unknown = event_counts([
            "1 node(s) had untolerated taint {compute: high-performance}",
            "1 node(s) were unschedulable",
            "2 node(s) didn't match Pod's node affinity/selector"])
        self.assertEqual(counts, {TAINT: 1, CORDON: 1, SELECTOR: 2})
        self.assertEqual(taints, ["compute: high-performance"])
        self.assertEqual(unknown, [])

    def test_unknown_scheduler_clause_is_not_discarded(self):
        _, _, unknown = event_counts(["pod has unbound immediate PersistentVolumeClaims"])
        self.assertEqual(unknown, ["pod has unbound immediate PersistentVolumeClaims"])

    def test_request_lower_bound_does_not_use_limits(self):
        raw = ("Containers:\n  a:\n    Limits:\n      cpu: 20\n      memory: 30Gi\n"
               "    Requests:\n      cpu: 100m\n      memory: 128Mi\n"
               "  b:\n    Requests:\n      cpu: 12\n      memory: 22Gi\n")
        self.assertEqual(request_lower_bound(raw, "cpu"), Decimal(12))
        self.assertEqual(request_lower_bound(raw, "memory"), Decimal(22 * 1024 ** 3))
        self.assertIsNone(request_lower_bound("    Limits:\n      cpu: 10\n", "cpu"))

    def test_allocatable_alias_and_conflict(self):
        self.assertEqual(quantity("125m", "cpu"), Decimal("0.125"))
        self.assertEqual(quantity("1Gi", "memory"), 1024 ** 3)
        self.assertEqual(allocatable({"allocatable": {"cpu": "8"}}, "cpu"), Decimal(8))
        self.assertIsNone(allocatable({"allocatable": {"cpu": "8"},
                                       "allocatable_resources": {"cpu": "7"}}, "cpu"))
        self.assertIsNone(quantity("garbage", "cpu"))


class CompleteReadSetTest(unittest.TestCase):
    def test_required_nodes_are_not_independent_alternatives(self):
        goals = [Gap("verify:node-a", "missing"), Gap("verify:node-b", "missing")]
        actions = [Action("a", frozenset({"verify:node-a"})), Action("b", frozenset({"verify:node-b"}))]
        for strategy in ("cdea", "direct_fill"):
            one = plan(goals, (), actions, (), 1, strategy=strategy, required_together=True)
            self.assertIsNone(one["selected"])
            two = plan(goals, (), actions, (), 2, strategy=strategy, required_together=True)
            self.assertIsNotNone(two["selected"])
            self.assertEqual(two["nominal_calls_to_branch"], 2)
            self.assertEqual(two["strategy"], strategy)
        self.assertIsNotNone(plan(goals, (), actions, (), 1)["selected"])

    def test_required_unreachable_member_blocks_all(self):
        goals = [Gap("verify:node-a", "missing"), Gap("verify:node-b", "missing")]
        actions = [Action("a", frozenset({"verify:node-a"}))]
        self.assertIsNone(plan(goals, (), actions, (), 4, required_together=True)["selected"])


if __name__ == "__main__":
    unittest.main()
