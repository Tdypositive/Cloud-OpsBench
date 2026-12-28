import unittest

from blind_three_lineage import node_match, kind
from blind_three_lineage_controls import substitution


class Lineage(unittest.TestCase):
    def test_distinguish_typed_resource(self):
        self.assertEqual(node_match("node/x", "x"), "typed")
        self.assertEqual(node_match("x", "x"), "bare")
        for obj in ("app/x", "node/x2", "node/prefix-x", "pod/x"):
            self.assertEqual(node_match(obj, "x"), "no")
        self.assertEqual(kind("app/x"), "app")
        self.assertEqual(kind("node/x"), "node")

    def test_substitution_not_answer_repair(self):
        group = ("a","b")
        ids = {k: dict(root_cause=m, fault_object=o) for k,m,o in
               (("a","one","app/x"), ("b","two","app/x"), ("c","two","node/y"))}
        options = {group:{frozenset(["r","s"])}}
        original = ["a", "c"]
        result = substitution({group}, options, ids, "c", original, ["r"])
        self.assertEqual(result, [dict(position=2, group=True, sources_sufficient=False)])
        self.assertEqual(original, ["a", "c"])
        self.assertTrue(substitution({group}, options, ids, "c", original, ["r","s"])[0]["sources_sufficient"])
        self.assertFalse(substitution({group}, options, ids, "c", ["a","b"], ["r","s"])[0]["group"])

    def test_multiple_rivals_permutation(self):
        ids = {k: dict(root_cause="m", fault_object=k) for k in "abc"}
        for mapping in (ids,dict(reversed(list(ids.items())))):
            result = substitution({("a","b")}, {("a","b"):set()}, mapping, "c", ["a","c"], [])
            self.assertEqual(len(result), 2)
            self.assertEqual(sum(r["group"] for r in result), 1)
