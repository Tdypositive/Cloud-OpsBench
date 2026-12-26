"""Check scope, switching, abstention and synthetically controlled channel changes."""
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from controls86 import retime,channels
from creation_purpose86 import group, plan, profile, contrast
from asrs_decision import Finding,Candidate
from purpose85 import endpoints,selectors,matches


class Planning(unittest.TestCase):
    def setUp(self):
        self.ledger = NS(namespace="space", entries=[dict(step=4,status="observed",error=None,
             tool="DescribeResource",args=dict(resource_type="deployment",name="work",namespace="space"))],
             evaluated=[],state={},steps=[NS()])
        self.scope = ["creation","space","work","active"]
        self.wire = dict(tool="GetResources",arguments=dict(namespace="space",resource_type="endpoints"),basis=4)
        self.rows = [dict(check=self.wire,goals=["service_impact"])]
        self.add("one")

    def add(self,name):
        p=Finding(frozenset({4}))
        self.ledger.evaluated.append((Candidate(name,"snapshot",p,p,p,Finding()),
             dict(competition_scope_key=list(self.scope),candidate_source="observed",validator="snapshot_account")))

    def choose(self,impact=False,rival=False):
        return plan(self.ledger,{},self.rows,"offer",investigate_impact=impact,check_rival=rival)

    def test_original_impact_goal_remains_available(self):
        self.assertIsNone(self.choose())
        self.assertIsNone(self.choose(False,True))
        self.assertEqual(self.choose(True),("original",self.wire))
        self.assertEqual(self.choose(True,True),("original",self.wire))
        self.assertFalse(profile(self.ledger)["strict"])

    def test_scoped_direct_read_precedes_optional_impact(self):
        with patch("creation_purpose86.contrast",return_value=("direct","wire")):
            self.assertEqual(self.choose(True,True),("direct","wire"))
            self.assertEqual(self.choose(False,True),("direct","wire"))
            self.assertEqual(self.choose(True,False),("original",self.wire))

    def test_scope_mismatch_and_draft_only(self):
        self.add("other")
        self.ledger.evaluated[1][1]["competition_scope_key"][-1]="different"
        self.assertFalse(group(self.ledger))
        self.assertEqual(self.choose(),("original",self.wire))
        self.ledger.evaluated[1][1]["candidate_source"]="draft"
        self.assertEqual(len(group(self.ledger)),1)

    def test_two_active_explanations(self):
        self.add("other")
        self.assertEqual(self.choose(False,True),("original",self.wire))
        self.assertIsNone(contrast(self.ledger,{}))

    def test_unbound_or_foreign_action_not_intercepted(self):
        self.ledger.entries[0]["args"]["namespace"]="other"
        self.assertEqual(self.choose(),("original",self.wire))
        self.ledger.entries[0]["args"]["namespace"]="space"
        self.wire["arguments"]["resource_type"]="services"
        self.assertEqual(self.choose(),("original",self.wire))

    def test_nonservice_or_multiple_goals(self):
        self.rows[0]["goals"]=["owner_binding"]
        self.assertEqual(self.choose(),("original",self.wire))
        self.rows[0]["goals"]=["service_impact"]
        self.rows *= 2
        self.assertEqual(self.choose(),("original",self.wire))
        self.assertIsNone(plan(self.ledger,{},self.rows,"unresolved_tie",investigate_impact=True,check_rival=True))

    def test_ambiguous_or_conflicting_history(self):
        self.ledger.state["conflicts"]=["bad"]
        self.assertIsNone(contrast(self.ledger,{}))
        self.ledger.state={}
        with patch("creation_purpose86._active_pairs",return_value=[1,2]):
            self.assertIsNone(contrast(self.ledger,{}))

    def test_do_not_admit_unknown_source_or_unregistered_tool(self):
        with patch("creation_purpose86._active_pairs",return_value=[1]):
            for refs in ({4},{8}):
                with patch("creation_purpose86._stage",return_value=("check",self.wire,refs)):
                    self.assertIsNone(contrast(self.ledger,{}))


class Controls(unittest.TestCase):
    def test_fixture_retimes_both_rows_and_drops_aggregate(self):
        raw='Events:\n Warning FailedCreate 1s controller serviceaccount "acct" not found\n Warning FailedCreate 9s (x2 over 1m) controller exceeded quota: x'
        a=retime(raw,"90s","20s",False).splitlines()
        b=retime(raw,"90s","20s",True).splitlines()
        self.assertEqual(a[1:],b[1:][::-1])
        self.assertNotIn("(x2",a[-1])
        self.assertIn("90s",a[1])
        self.assertIn("20s",a[2])

    def test_match_controls_are_distinct_and_rename_safe(self):
        for labels in ({"app":"w"},{"role":"z"}):
            for name,(raw,table,count) in channels(labels).items():
                e = endpoints(raw) or {}
                s = selectors(table)
                self.assertEqual(sum(v=="empty" and matches(labels,s.get(k)) for k,v in e.items()),count)
                if name=="populated":
                    self.assertIn("populated",e.values())
