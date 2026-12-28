"""Synthetic, non-billable controls for membership, timing and alternative histories."""
import unittest

from asrs_scheduling import CORDON, SELECTOR, TAINT
from placement_contrast83 import held_out, variations
from placement_timing83 import assess, failure_age, order, alternate_histories, last_loss


class TimingTest(unittest.TestCase):
    def setUp(self):
        self.bound = dict(node="node-a", others=["node-b"], failure=[69,71])
        self.variants = variations(self.bound)

    def result(self, variant, **change):
        args = dict(resource_type="nodes", name="node-a")
        args.update(change)
        return assess(self.bound,"DescribeResource",args,self.variants[variant])

    def test_failure_requires_one_interpretable_row(self):
        row = " Warning FailedScheduling 70s (x3 over 9m) default-scheduler 0/4 nodes are available: reason"
        self.assertEqual(failure_age(row),[69,71])
        for bad in (None,"",row+"\n"+row,row.replace("70s","unknown"),
                    row.replace("default-scheduler","other"),row.replace("0/4","1/4")):
            self.assertIsNone(failure_age(bad))

    def test_conditional_order_only(self):
        for name,direction in (("earlier","before"),("later","after")):
            row = self.result(name)
            self.assertEqual(row["order_at_unknown_skew"],"unknown")
            self.assertEqual(order(row["lead_range_if_aligned"],0),direction)
            self.assertEqual(row["incident_link"],"unknown")
        self.bound["failure"] = None
        self.assertEqual(self.result("earlier")["status"], "no_unique_failure_time")

    def test_strict_bounds(self):
        self.assertEqual(order([9,13],8),"before")
        self.assertEqual(order([9,13],9),"overlap")
        self.assertEqual(order([-13,-9],9),"overlap")
        self.assertEqual(order([-13,-9],8),"after")
        for invalid in (-1,False,1.2):
            with self.assertRaises(ValueError):
                order([1,2],invalid)

    def test_other_node_and_wrong_identity(self):
        self.assertEqual(self.result("earlier",name="node-b")["status"],"out_of_scope")
        self.assertEqual(self.result("earlier",resource_type="pod")["status"],"out_of_scope")
        self.assertEqual(self.result("wrong_identity")["status"],"identity_unverified")

    def test_local_vs_inventory_conflict(self):
        self.assertEqual(self.result("conflict")["status"],"state_conflict")
        reverse = self.result("reverse")
        self.assertEqual(reverse["local_direction"],"toward_enabled")
        self.assertEqual(reverse["status"],"inventory_disagreement")
        self.assertIsNone(reverse["lead_range_if_aligned"])

    def test_partial_events_and_overlap(self):
        for variant,expected in (("overlap","order_unknown"),("missing","no_pair"),("single","no_pair")):
            result = self.result(variant)
            self.assertEqual(result["status"],expected)
            self.assertEqual(order(result["lead_range_if_aligned"],0),"unknown")


class ContrastTest(unittest.TestCase):
    def test_both_histories_share_final_sets(self):
        for names in (("a","b","c"), ("q","y","x")):
            x,y,z = names
            for rival in (SELECTOR, TAINT):
                blocks = {CORDON:[x,z],rival:[y,z]}
                for pair in ((CORDON,rival),(rival,CORDON)):
                    worlds = alternate_histories(names,blocks,pair,x)
                    self.assertEqual(worlds,dict(initial_clear=2, if_rival_earlier=CORDON,
                                                 if_rival_later=rival))
                    self.assertEqual(blocks,{CORDON:[x,z],rival:[y,z]})

    def test_no_unwarranted_distinction(self):
        for blocks in ({CORDON:["a","b"],TAINT:["b"]},
                       {CORDON:["a"],TAINT:["b"],SELECTOR:["a"]},
                       {CORDON:["a"],TAINT:[]}, {CORDON:["a"],TAINT:["b","z"]}):
            self.assertIsNone(alternate_histories({"a","b"},blocks,[CORDON,TAINT],"a"))
        self.assertIsNone(last_loss({"a"},{"x":{"a"}},[("x",{"a"})]))
        self.assertIsNone(last_loss({"a"},{"x":set()},[("y",{"a"})]))

    def test_same_case_repeats_are_never_training_examples(self):
        def row(case, label, features=("x","y")):
            return dict(case=case,truth=label,mechanisms=features)
        a,b,c = row("a","x"),row("b","y"),row("c","z",("x","z"))
        self.assertEqual(held_out([a,a,a,b,c]),dict(correct=0,covered=4,unknown=1))
        self.assertEqual(held_out([a,a]),dict(unknown=2))

    def test_ties_have_no_prediction(self):
        def item(k,y):
            return dict(case=k,truth=y,mechanisms=("x","y"))
        result=held_out([item("one","x"),item("two","x"),item("three","y")])
        self.assertEqual(result,dict(covered=1,correct=0,unknown=2))
