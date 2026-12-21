import unittest
from types import SimpleNamespace as NS
from review_candidate_gap import scoped_hypothesis, comparison_list, visible_history


def candidate(obj="asset", **values):
    flags = dict(B="supported", M="supported", L="unknown", X="unknown")
    flags.update(values)
    return (NS(identity="reason@"+obj, conditions=flags, scope="snapshot"),
            dict(candidate_source="observed", competition_scope_key=["scope"]))


class TestComparison(unittest.TestCase):
    def test_full_binding(self):
        self.assertEqual(scoped_hypothesis([candidate()], ["scope"], "reason"),
                         dict(fault_object="asset",root_cause="reason"))

    def test_not_bound(self):
        for bad in (dict(B="unknown"),dict(M="refuted"),dict(L="conflict"),dict(X="conflict")):
            self.assertIsNone(scoped_hypothesis([candidate(**bad)], ["scope"], "reason"))

    def test_distinct_targets(self):
        rows = [candidate("a"),candidate("b")]
        for order in (rows,rows[::-1]):
            self.assertIsNone(scoped_hypothesis(order,["scope"],"reason"))

    def test_other_scope(self):
        self.assertIsNone(scoped_hypothesis([candidate()],["other"],"reason"))

    def test_missing_or_disordered(self):
        h = dict(root_cause="cause",fault_object="target")
        for status, seen in (("no_pair",False),("state_conflict",True),("toward_disabled",False)):
            self.assertEqual(comparison_list([],h,status,seen),[])

    def test_preserve_rank_and_deduplicate(self):
        h = dict(root_cause="cause",fault_object="target")
        draft = [dict(h, fault_object="another", rank=1)]
        copy = comparison_list(draft,h,"toward_disabled",True)
        self.assertEqual(copy,[draft[0],dict(h,rank=2)])
        self.assertEqual(len(draft),1)
        self.assertEqual(comparison_list(copy,h,"toward_disabled",True),copy)

    def test_prompt_binding(self):
        raw = ("Name: n\nUnschedulable: true\nEvents:\n"
               " Normal NodeSchedulable 6m kubelet Node n status is now: NodeSchedulable\n"
               " Normal NodeNotSchedulable 1m kubelet Node n status is now: NodeNotSchedulable\n")
        spans = [dict(id="E-3.0",text=raw[:37]),dict(id="E-3.37",text=raw[37:])]
        body = dict(observations=[dict(step=-3,status="observed",tool="DescribeResource",
                                       arguments={"name":"n"},spans=spans)])
        self.assertTrue(visible_history(body,-3,"n"))
        self.assertFalse(visible_history(body,-3,"different"))
        self.assertFalse(visible_history(body,-4,"n"))
        spans[1]["id"]="E-3.38"
        self.assertFalse(visible_history(body,-3,"n"))
