import unittest
from cdea_scope_comparison import scope_comparison
from cdea_online_state import OnlineLedger
from cdea_diagnostic_goals import diagnostic_questions,diagnostic_question_prompt
import test_cdea_diagnostic_goals as goal
from test_asrs_code_defect import add


class ScopeComparisonTests(unittest.TestCase):
    def setUp(self):
        fx=goal.PlacementQuestionTests()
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

    def test_deterministic_discriminators_require_verified_scope_and_dedup(self):
        add(self.ledger,"GetResources",self.fx.labels,self.fx.label_raw)
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw)
        q,result=self.compare()
        contrast=result["location_comparison"]
        self.assertTrue(all(x=="no_validated_source" for x in contrast["direct_evidence_status"].values()))
        self.assertTrue(all(not x["incident_path_refs"] for x in contrast["rows"]))
        self.assertFalse(self.ledger.state.get("semantic",{}).get("H_proposed"))
        delay="path_scoped_network_delay"
        q["observability"]["direct_discriminators"][delay]="verified_observation"
        record=dict(channel=delay,node="node/host-y",window=q["window"],refs=[4,4],
                    incident_ref=q["basis_refs"][0],status="verified_in_scope")
        # This fixture stands for output already validated by an independent
        # source. No production code claims that this source is available.
        cases=[record,record,dict(record,refs=[5],window="other"),
               dict(record,refs=[6],incident_ref=10),dict(record,refs=[7],node="node/elsewhere"),
               dict(record,refs=[8],channel="path_scoped_packet_loss_rate"),
               dict(record,refs=[9],status="candidate_report"),dict(record,refs=[99])]
        view=scope_comparison(q,self.ledger.state["V"],verified_path_observations=cases,admitted_path_refs=range(1,10))["location_comparison"]
        self.assertEqual(view["direct_evidence_status"],dict(path_delay="verified_same_window_input",
                                    path_loss_rate="no_validated_source",executed_path="no_validated_source"))
        self.assertEqual(view["rows"][0]["incident_path_refs"],{})
        self.assertEqual(view["rows"][1]["incident_path_refs"],{"path_delay":[4]})
        self.assertEqual(view["rows"][1]["independent_candidate_verdicts"],
                         contrast["rows"][1]["independent_candidate_verdicts"])
        self.assertEqual(len(self.ledger.entries),3)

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


class ReconsiderationTests(unittest.TestCase):
    setUp=ScopeComparisonTests.setUp

    def placed(self):
        add(self.ledger,"GetResources",self.fx.labels,self.fx.label_raw)
        add(self.ledger,"GetResources",self.fx.wide,self.fx.wide_raw)

    def read_source(self):
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo\n")

    def inspect(self):
        from cdea_scope_comparison import reconsideration
        return reconsideration(self.ledger,self.ledger.actions[-1:],
            diagnostic_questions(self.ledger,self.fx.registry,10))

    def test_source_expansion_has_a_scoped_advisory(self):
        self.placed()
        self.read_source()
        rows=self.inspect()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]["source_ref"],4)
        self.assertEqual(rows[0]["basis_refs"],[1])
        self.assertEqual(rows[0]["target"],"app/demo")
        self.assertTrue(rows[0]["missing_validated_discriminators"])
        from types import SimpleNamespace
        acquisition=SimpleNamespace(registry=self.fx.registry,tools=SimpleNamespace(remaining=10))
        before=dict(self.ledger.state["V"])
        prompt=self.ledger.project(acquisition,5,set())
        self.assertIn("scope_reconsideration",prompt)
        self.assertEqual(before,self.ledger.state["V"])
        self.assertEqual(len(self.ledger.entries),4)
        self.assertNotIn("scope_reconsideration",self.ledger.project(acquisition,4,set()))

    def test_missing_placement_and_unrelated_scope_not_flagged(self):
        self.read_source()
        self.assertEqual(self.inspect(),[])
        self.placed()
        add(self.ledger,"GetSourceCode",{"app_name":"unrelated","file_path":"main.go"},"package other\n")
        self.assertEqual(self.inspect(),[])

    def test_independent_local_anchor_and_actual_discriminator_preserve_exploration(self):
        from unittest.mock import patch
        from cdea_scope_comparison import reconsideration
        self.placed()
        self.read_source()
        with patch("cdea_diagnostic_goals.independently_grounded_comparison",return_value=True):
            self.assertEqual(self.inspect(),[])
        questions=diagnostic_questions(self.ledger,self.fx.registry,10)
        q=next(q for q in questions if q["goal"]=="explain_network_scope_and_mechanism")
        q["observability"]["direct_discriminators"]["path_scoped_network_delay"]="admitted"
        self.assertEqual(reconsideration(self.ledger,self.ledger.actions[-1:],questions),[])

    def test_repeat_or_unavailable_not_new_direction(self):
        self.placed()
        self.read_source()
        self.read_source()
        self.assertEqual(self.inspect(),[])
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"other.go"},"",error="unavailable")
        self.assertEqual(self.inspect(),[])


    def test_distinct_source_read_does_not_repeat_advisory_without_changed_evidence(self):
        from types import SimpleNamespace
        self.placed()
        self.read_source()
        acquisition=SimpleNamespace(registry=self.fx.registry,tools=SimpleNamespace(remaining=10))
        self.assertIn("scope_reconsideration",self.ledger.project(acquisition,5,set()))
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"other.go"},"package other\n")
        self.assertTrue(self.inspect())
        self.assertNotIn("scope_reconsideration",self.ledger.project(acquisition,4,set()))
        self.assertEqual(len(self.ledger.entries),5)

    def test_delivery_rearms_on_new_basis_capability_or_target(self):
        from cdea_scope_comparison import deliver_reconsiderations
        previous={}
        row={"goal":"check_scope","target":"app/demo","scope":"no_anchor",
             "source_ref":7,"basis_refs":[1],"missing_validated_discriminators":["path"]}
        events, skipped=deliver_reconsiderations([row,dict(row,source_ref=8)],previous)
        self.assertEqual((events,skipped),([dict(row,source_ref=8)],0))
        self.assertEqual(deliver_reconsiderations([dict(row,source_ref=9)],previous),([],0))
        new_basis=dict(row,basis_refs=[2,1,1])
        self.assertEqual(deliver_reconsiderations([new_basis],previous),([new_basis],0))
        self.assertEqual(deliver_reconsiderations([dict(new_basis,basis_refs=[1,2])],previous),([],0))
        new_cap=dict(new_basis,missing_validated_discriminators=["trace"])
        self.assertEqual(deliver_reconsiderations([new_cap],previous),([new_cap],0))
        other=dict(new_cap,target="app/other")
        self.assertEqual(deliver_reconsiderations([other],previous),([other],0))

    def test_delivery_does_not_mark_omitted_targets_as_seen(self):
        from cdea_scope_comparison import deliver_reconsiderations
        previous={}
        rows=[{"goal":"check_scope","target":f"app/{i}","scope":"no_anchor",
               "source_ref":i+2,"basis_refs":[1],"missing_validated_discriminators":["path"]}
              for i in range(4)]
        self.assertEqual(deliver_reconsiderations(rows,previous),(rows[1:],1))
        self.assertEqual(deliver_reconsiderations([rows[0]],previous),([rows[0]],0))
