"""Real action-admission tests over synthetic admitted observations."""
import json
import unittest
from types import SimpleNamespace

from pydantic import BaseModel
from asrs_decision import Candidate, Finding
from snapshot_read_plan import snapshot_read_plan


class Describe(BaseModel):
    namespace: str
    resource_type: str
    name: str


class SnapshotPlanTest(unittest.TestCase):
    def setUp(self):
        self.registry = {"DescribeResource": SimpleNamespace(args_schema=Describe)}
        self.ledger = SimpleNamespace(namespace="demo",
            entries=[{"step": 1, "tool": "GetClusterConfiguration", "args": {}, "status": "observed"}],
            steps=[SimpleNamespace(action_input={}, observation="node-a node-b node-z")])

    def offer(self, name, basis=1, kind="nodes", namespace="demo"):
        return {"tool": "DescribeResource", "arguments": {"namespace": namespace,
                "resource_type": kind, "name": name}, "basis": basis,
                "supports": "The observed node corroborates the current resource condition.",
                "challenges": "The observed node does not establish the current condition."}

    def row(self, identity, names, together=False, **kwargs):
        candidate = Candidate(identity, "snapshot", Finding(frozenset({1})),
                    kwargs.get("mechanism", Finding()), Finding(), kwargs.get("exclusion", Finding()))
        checks = [self.offer(n) if isinstance(n, str) else n for n in names]
        return candidate, {"next_checks": checks, "all_next_checks_required": together}

    def plan(self, rows, budget, strategy="cdea", attempted=()):
        return snapshot_read_plan(rows, "lead", self.ledger, self.registry, attempted, budget, strategy)

    def test_complete_read_sets_distinguish_rankings_with_surplus(self):
        rows = [self.row("lead", ["node-a", "node-b"], True), self.row("rival", ["node-z"])]
        a, wire = self.plan(rows, 3)
        b, direct = self.plan(rows, 3, "direct_fill")
        self.assertEqual(wire["arguments"]["name"], "node-z")
        self.assertEqual(direct["arguments"]["name"], "node-a")
        self.assertEqual(a["policy_comparison"], b["policy_comparison"])
        self.assertEqual(a["policy_comparison"]["status"], "different")
        self.assertEqual(a["verified_slots"], [])
        self.assertEqual(a["read_goal_scope"], "current_validator_batch_not_verified_condition")

    def test_reservation_and_unaffordable_lead(self):
        rows = [self.row("lead", ["node-a", "node-b"], True), self.row("rival", ["node-z"])]
        for strategy in ("cdea", "direct_fill"):
            plan, wire = self.plan(rows, 2, strategy)
            self.assertTrue(plan["lead_batch_budget_reserved"])
            self.assertIn(wire["arguments"]["name"], {"node-a", "node-b"})
            plan, wire = self.plan(rows, 1, strategy)
            self.assertFalse(plan["lead_batch_within_budget"])
            self.assertIsNone(wire)

    def test_identical_read_batches_collapse(self):
        rows = [self.row("lead", [self.offer("node-a", kind="pods")]),
                self.row("rival1", [self.offer("node-a", kind="pods")]),
                self.row("rival2", [self.offer("node-a", kind="pod")])]
        plan, wire = self.plan(rows, 2)
        self.assertEqual(len(plan["pool"]), 1)
        self.assertEqual(len(plan["branches"]), 1)
        self.assertEqual(len(plan["pool"][0]["nominal_outputs"]), 1)
        self.assertEqual(plan["distinct_read_batches"][0]["candidates"], ["lead", "rival1", "rival2"])
        self.assertEqual(wire["arguments"]["resource_type"], "pods")

    def test_one_read_serves_distinct_batches(self):
        rows = [self.row("lead", ["node-a", "node-b"], True), self.row("rival", ["node-a"])]
        plan, wire = self.plan(rows, 2)
        self.assertEqual(wire["arguments"]["name"], "node-a")
        self.assertEqual(plan["shared_read_actions"], 1)
        self.assertEqual(len(plan["branches"]), 2)

    def test_rejected_anchor_cannot_inherit_shared_admission(self):
        rows = [self.row("lead", ["node-a"]), self.row("rival", [self.offer("node-a", basis=99)])]
        plan, _ = self.plan(rows, 2)
        self.assertEqual(plan["distinct_read_batches"][0]["candidates"], ["lead"])
        self.assertEqual(plan["candidate_read_sets"][1]["rejected_offers"], 1)

    def test_required_rejected_member_blocks_batch(self):
        rows = [self.row("lead", ["node-a", self.offer("node-b", namespace="other")], True),
                self.row("rival", ["node-z"])]
        plan, wire = self.plan(rows, 3)
        self.assertIsNone(wire)
        self.assertFalse(plan["lead_batch_within_budget"])
        self.assertEqual(plan["candidate_read_sets"][0]["rejected_offers"], 1)

    def test_attempted_and_conflicting_candidates_are_not_reoffered(self):
        rows = [self.row("lead", ["node-a"]), self.row("rival", ["node-z"],
                    mechanism=Finding(source_conflicts=frozenset({1, 2})))]
        plan, wire = self.plan(rows, 2)
        signature = json.dumps([wire["tool"], wire["arguments"]], sort_keys=True)
        self.assertEqual(len(plan["candidate_read_sets"]), 1)
        plan, wire = self.plan(rows, 2, attempted={signature})
        self.assertIsNone(wire)

    def test_unaffordable_rival_does_not_inflate_nominal_slots(self):
        rows = [self.row("lead", ["node-a"]), self.row("rival", ["node-a", "node-b", "node-z"], True)]
        plan, wire = self.plan(rows, 2)
        self.assertEqual(len(plan["branches"]), 1)
        self.assertEqual(plan["shared_read_actions"], 0)
        self.assertFalse(plan["candidate_read_sets"][1]["within_budget"])
        self.assertEqual(wire["arguments"]["name"], "node-a")


    def test_rival_batch_cannot_spend_reserved_lead_budget(self):
        # Lead requires three reads and the rival requires two disjoint reads.
        # Four calls suffice for either batch alone, but not for both.
        self.ledger.steps[0].observation += " node-c node-y"
        rows = [self.row("lead", ["node-a", "node-b", "node-c"], True),
                self.row("rival", ["node-y", "node-z"], True)]
        for strategy in ("cdea", "direct_fill"):
            plan, wire = self.plan(rows, 4, strategy)
            self.assertIn(wire["arguments"]["name"], {"node-a", "node-b", "node-c"})
            self.assertEqual(plan["budget_incompatible_batches"], 1)
            rival = next(b for b in plan["distinct_read_batches"] if b["candidates"] == ["rival"])
            self.assertEqual(rival["nominal_joint_calls_with_lead"], 5)
            self.assertFalse(rival["jointly_within_budget"])
        plan, wire = self.plan(rows, 5)
        self.assertEqual(plan["budget_incompatible_batches"], 0)
        self.assertIn(wire["arguments"]["name"], {"node-y", "node-z"})

    def test_shared_batch_read_counts_once_for_joint_budget(self):
        self.ledger.steps[0].observation += " node-c"
        rows = [self.row("lead", ["node-a", "node-b", "node-c"], True),
                self.row("rival", ["node-a", "node-z"], True)]
        plan, wire = self.plan(rows, 4)
        rival = next(b for b in plan["distinct_read_batches"] if b["candidates"] == ["rival"])
        self.assertEqual(rival["nominal_joint_calls_with_lead"], 4)
        self.assertTrue(rival["jointly_within_budget"])
        self.assertEqual(plan["budget_incompatible_batches"], 0)
        self.assertEqual(plan["shared_read_actions"], 1)


    def test_alternative_read_must_individually_fit_joint_budget(self):
        self.ledger.steps[0].observation += " node-c"
        rows = [self.row("lead", ["node-a", "node-b", "node-c"], True),
                self.row("rival", ["node-a", "node-z"])]
        plan, wire = self.plan(rows, 3)
        rival = next(b for b in plan["distinct_read_batches"] if b["candidates"] == ["rival"])
        self.assertEqual(len(rival["jointly_admitted_reads"]), 1)
        self.assertIn("node-a", rival["jointly_admitted_reads"][0])
        self.assertEqual(wire["arguments"]["name"], "node-a")


    def recovery(self, rows, budget, strategy="cdea", attempted=()):
        return snapshot_read_plan(rows, "lead", self.ledger, self.registry, attempted,
                                  budget, strategy, multi_candidate=True)

    def test_recovery_when_lead_has_no_read_or_unaffordable_batch(self):
        for lead in (self.row("lead", []), self.row("lead", ["node-a","node-b"], True)):
            for strategy in ("cdea","direct_fill"):
                with self.subTest(lead=lead[1],strategy=strategy):
                    rows = [lead,self.row("alternative",["node-z"])]
                    plan,wire = self.recovery(rows,1,strategy)
                    self.assertEqual(wire["arguments"]["name"],"node-z")
                    self.assertEqual(plan["planning_mode"],"alternative_recovery")
                    self.assertEqual(plan["alternative_reachable_batches"],1)
                    self.assertFalse(plan["lead_batch_within_budget"])
                    self.assertEqual(plan["verified_slots"],[])
                    batch=plan["distinct_read_batches"][0]
                    self.assertEqual(batch["nominal_independent_calls"],1)
                    self.assertIsNone(batch["nominal_joint_calls_with_lead"])
                    self.assertIsNone(self.plan(rows,1,strategy)[1])

    def test_recovery_does_not_bypass_admission_conflict_or_budget(self):
        rows=[self.row("lead",[]),
              self.row("invalid",[self.offer("node-a",basis=99)]),
              self.row("conflict",["node-b"],mechanism=Finding(source_conflicts=frozenset({1}))),
              self.row("refuted",["node-b"],mechanism=Finding(negative=frozenset({1}))),
              self.row("batch",["node-a",self.offer("node-b",namespace="other")],True),
              self.row("alternative",["node-z"])]
        plan,wire=self.recovery(rows,1)
        self.assertEqual(wire["arguments"]["name"],"node-z")
        self.assertEqual(plan["alternative_reachable_batches"],1)
        sig=json.dumps([wire["tool"],wire["arguments"]],sort_keys=True)
        self.assertIsNone(self.recovery(rows,1,attempted={sig})[1])
        self.assertIsNone(self.recovery(rows,0)[1])

    def test_recovery_preserves_joint_reservation_when_lead_reachable(self):
        rows=[self.row("lead",["node-a","node-b"],True),self.row("alternative",["node-z"])]
        for strategy in ("cdea","direct_fill"):
            plan,wire=self.recovery(rows,2,strategy)
            self.assertEqual(plan["planning_mode"],"lead_or_competition")
            self.assertTrue(plan["lead_batch_budget_reserved"])
            self.assertIn(wire["arguments"]["name"],{"node-a","node-b"})
            self.assertEqual(plan["budget_incompatible_batches"],1)


    def test_graded_snapshot_quality_precedes_shortest_read_batch(self):
        lead=self.row("lead",["node-a","node-b"],True)
        lead[1]["next_check_obligations"]=["M","L"]
        rival=self.row("rival",["node-z"])
        rows=[lead,rival]
        old,old_wire=self.plan(rows,3)
        self.assertEqual(old_wire["arguments"]["name"],"node-z")
        plans=[]
        for strategy in ("cdea","direct_fill"):
            plan,wire=snapshot_read_plan(rows,"lead",self.ledger,self.registry,(),3,strategy,multi_candidate=True)
            self.assertIn(wire["arguments"]["name"],{"node-a","node-b"})
            self.assertEqual(plan["verified_slots"],[])
            self.assertEqual(plan["quality_priority"]["selected_score"],[0,2,1,0])
            plans.append(plan)
        self.assertEqual(plans[0]["pool"],plans[1]["pool"])
        self.assertEqual(plans[0]["policy_comparison"],plans[1]["policy_comparison"])


if __name__ == "__main__":
    unittest.main()
