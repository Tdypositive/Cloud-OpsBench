"""Shared predicate regressions; inputs must already have comparable units."""
import unittest
from decimal import Decimal
from asrs_predicates import exceeds_all_bounds, complete_partition


class EvidencePredicateTest(unittest.TestCase):
    def test_absolute_capacity_and_quota_reuse(self):
        self.assertTrue(exceeds_all_bounds("12",["8","8","8"]))
        self.assertFalse(exceeds_all_bounds("12",["8","12"]))
        self.assertTrue(exceeds_all_bounds("2",["10"],used="9"))
        self.assertFalse(exceeds_all_bounds("2",["10"],used="8"))
        self.assertTrue(exceeds_all_bounds(Decimal("1.00000000000000000000000000001"),[1]))

    def test_missing_invalid_and_empty_domains_not_positive(self):
        for req,bounds,used in ((1,[],0),(1,[None],0),(0,[0],0),
            (1,["NaN"],0),(1,["Infinity"],0),(1,[-1],0),
            (True,[0],0),(1,[0],-1),(1,[0],None)):
            self.assertFalse(exceeds_all_bounds(req,bounds,used=used))
        self.assertFalse(complete_partition([],[],[]))
        self.assertFalse(complete_partition({"a","b"},{"a"},set()))
        self.assertFalse(complete_partition({"a","b"},{"a"},{"a","b"}))
        self.assertFalse(complete_partition({"a","b"},{"a"},{"b","c"}))
        self.assertTrue(complete_partition({"a","b"},{"a"},{"b"}))


if __name__=="__main__":
    unittest.main()
