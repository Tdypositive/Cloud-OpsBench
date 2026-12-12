import unittest
from cdea_scope_comparison import scope_comparison
from cdea_online_state import OnlineLedger
from cdea_diagnostic_goals import diagnostic_questions,diagnostic_question_prompt
from test_cdea_diagnostic_goals import PlacementQuestionTests
from test_asrs_code_defect import add


class ScopeComparisonTests(unittest.TestCase):
    def setUp(self):
        fx=PlacementQuestionTests()
        fx.setUp()
        self.ledger=OnlineLedger("boutique")
        self.fx=fx
        add(self.ledger,"GetAlerts",{},fx.ledger.steps[0].observation)

    def compare(self):
        q=diagnostic_questions(self.ledger,self.fx.registry,10)[0]
        return q,scope_comparison(q,self.ledger.state["V"])

    def test_signal_and_related_location_remain_distinct(self):
        add(self.ledger,"GetResources",self.fx.labels,self.fx.label_raw)
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw)
        q,v=self.compare()
        self.assertIn("node_comparison",q)
        self.assertNotIn("node_comparison",v)
        a,b=v["location_comparison"]["rows"]
        self.assertEqual(a["observed_here"],{"tcp_retransmission":[1]})
        self.assertEqual(a["related_affected_objects"],[])
        self.assertEqual(b["observed_here"],{})
        self.assertEqual(b["related_affected_objects"],
                         [dict(app="app/demo",alert_refs=[1],placement_refs=[2,3])])
        for row in (a,b):
            self.assertTrue(all(set(x.values())=={"unknown"} for x in row["independent_candidate_verdicts"].values()))
        self.assertEqual(v["observability"]["direct_discriminators"],q["observability"]["direct_discriminators"])
        self.assertNotIn("context_channels",v["observability"])
        self.assertIn("node/host-y",diagnostic_question_prompt(self.ledger,self.fx.registry,10,compact=True))
        self.assertIn("location_comparison",diagnostic_question_prompt(self.ledger,self.fx.registry,10))

    def test_missing_placement_is_not_exclusion(self):
        _,v=self.compare()
        self.assertEqual(v["location_comparison"]["unresolved_affected_objects"],["app/demo"])
        self.assertEqual(len(v["location_comparison"]["rows"]),1)
        self.assertIn("not refutation",v["location_comparison"]["interpretation"])

    def test_conflicting_placement_does_not_create_related_location(self):
        add(self.ledger,"GetResources",self.fx.labels,self.fx.label_raw)
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw)
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw.replace("host-y","host-z"))
        _,v=self.compare()
        self.assertEqual(v["placement_status"],"conflicting_displayed_placement")
        self.assertEqual(len(v["location_comparison"]["rows"]),1)
        self.assertEqual(v["location_comparison"]["unresolved_affected_objects"],["app/demo"])

    def test_legacy_and_unrelated_questions_unchanged(self):
        q={"goal":"resource_supply_vs_demand","target":"app/demo"}
        self.assertEqual(scope_comparison(q,{}),q)
        self.assertNotIn("location_comparison",diagnostic_question_prompt(self.fx.ledger,self.fx.registry,10))

    def test_does_not_change_verdicts_or_ledger(self):
        import copy
        before=copy.deepcopy(self.ledger.state)
        self.compare()
        diagnostic_question_prompt(self.ledger,self.fx.registry,10)
        self.assertEqual(before,self.ledger.state)
