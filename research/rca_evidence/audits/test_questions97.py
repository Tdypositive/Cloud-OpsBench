"""Synthetic controls, no model or benchmark labels."""
from fractions import Fraction
import unittest

from replay97 import eligible, focus, hints, inventory, kind, tokens
from evidence_questions97 import Fact, compare, priority, expected
from controls97 import identifiers


def step(raw, name="GetResources", **opts):
    return dict(action_type="tool", action_name=name, action_input=dict(namespace="n", **opts),
                observation=raw, step_id=1, error=None)


class Questions(unittest.TestCase):
    def test_type_and_scope(self):
        scope = ("n", "obj", "t1")
        def fact(v):
            return Fact(scope, "count", v, 1)
        def check(other):
            return compare(scope, "count", [fact(2)], "at_least", other)
        self.assertEqual(check([]), "unknown")
        self.assertEqual(check([fact(True)]), "unknown")
        self.assertEqual(check([fact(2), fact(3)]), "conflict")
        self.assertEqual(check([fact(2), fact(2)]), "met")
        self.assertEqual(check([fact(4)]), "unmet")
        for f in [Fact(scope,"ms",1,1), Fact(scope,"count",3,0),
                  Fact(("n","obj","t2"),"count",1,2), Fact(("else","obj","t1"),"count",1,3)]:
            self.assertEqual(check([f]), "unknown")

    def test_same_operators(self):
        for unit, rel, left, right in [
            ("port", "member", 123, frozenset({456})),
            ("labels", "covers", frozenset({"a"}), frozenset({"a","b"})),
            ("millicores", "at_most", 400, 350),
            ("milliseconds", "at_most", 880, 720),
        ]:
            s = ("space","bound","window")
            self.assertEqual(compare(s,unit,[Fact(s,unit,left,1)],rel,[Fact(s,unit,right,2)]),"unmet")

    def test_equivariance_and_abstention(self):
        for names in (("a","b","c"), ("z","u","w")):
            a,b,c = names
            m = {a:"unmet", b:"unmet", c:"met"}
            for table in [m, dict(reversed(list(m.items())))]:
                group = priority(table,{c})["selective"]
                self.assertEqual(group,{a,b})
                self.assertEqual(expected(group,{a}),Fraction(1,2))
            self.assertFalse(priority({a:"met"},set())["selective"])

    def test_reject_partial_and_unbound_rows(self):
        for raw in ["NAME READY\na 0/1\na 0/1", "NAME READY\nx ?/1", "no resources"]:
            self.assertIsNone(inventory(step(raw,resource_type="pod"),"n",kind))
        s = step("NAME READY\nx 0/1",resource_type="pod")
        self.assertIsNone(inventory(s,"other",kind))
        self.assertEqual(inventory(s,"n",kind), ("pods",{"x":"unmet"}))
        self.assertEqual(list(eligible([s],"n",{})),[])

    def test_name_cue_requires_prior_receipt(self):
        a = step("name-one", "GetErrorLogs",service_name="reporter")
        b = step("name-one","GetAppYAML",app_name="name-one")
        self.assertEqual(hints([b],"n",set())["previous_literal"],0)
        self.assertEqual(hints([a,b],"n",set())["previous_literal"],1)
        self.assertEqual(focus([a],"other"),(set(),set()))
        self.assertEqual(focus([dict(a,error="failure")],"n"),(set(),set()))
        self.assertNotIn("name",tokens("name-one"))

    def test_non_unique_ip(self):
        table = "NAME TYPE CLUSTER-IP\na ClusterIP 10.4.4.1"
        tokens_seen = tokens("dial 10.4.4.1:80")
        self.assertEqual(identifiers(table,{"a"},tokens_seen),{"a"})
        self.assertFalse(identifiers(table+"\nb ClusterIP 10.4.4.1",{"a","b"},tokens_seen))
