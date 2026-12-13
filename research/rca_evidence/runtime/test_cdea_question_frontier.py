"""Cross-family planner tests over independently admitted current inputs."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from pydantic import BaseModel
from test_asrs_code_defect import add,listing,manifest
import test_cdea_diagnostic_goals as fixtures
from native_semantic_acquisition import semantic_input_choices
from asrs_code_defect import listed_source_inquiries
from cdea_question_frontier import compare,source_batches


class SourceArgs(BaseModel):
    app_name:str
    file_path:str


class QuestionFrontierTest(unittest.TestCase):
    def setUp(self):
        fixture=fixtures.PlacementQuestionTests()
        fixture.setUp()
        self.ledger=fixture.ledger
        self.registry={**fixture.registry,"GetSourceCode":SimpleNamespace(args_schema=SourceArgs)}
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())

    def planned(self,budget=5):
        return semantic_input_choices([],self.ledger,self.registry,budget,
            scoped_source_offers=listed_source_inquiries(self.ledger))

    def test_compare_scoped_context_with_generic_source_inventory(self):
        p=self.planned()
        self.assertIsNotNone(p)
        result=compare(self.ledger,self.registry,5,p)
        self.assertEqual(result["status"],"compared")
        self.assertEqual(result["selected_goal"],"network_scope_placement")
        self.assertEqual({r["tier"] for r in result["rows"]},{0,1})
        self.assertEqual(result["selected"],result["legacy"])
        self.assertEqual(len(self.ledger.entries),3)

    def test_independent_local_oom_changes_source_comparison_tier(self):
        pod=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
             "Status: Running\nControlled By: ReplicaSet/demo-123\n"
             "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        add(self.ledger,"DescribeResource",{"resource_type":"pods","namespace":"boutique","name":"demo-123"},pod)
        result=compare(self.ledger,self.registry,5,self.planned())
        self.assertEqual(result["selected_goal"],"source_mechanism_comparison")
        self.assertEqual({r["tier"] for r in result["rows"]},{1,2})
        self.assertIn('"demo"',result["selected"])

    def test_incomplete_or_unregistered_batch_not_admitted(self):
        p=self.planned()
        self.assertEqual(source_batches(self.ledger,self.registry,1,p),source_batches(self.ledger,self.registry,5,p))
        self.assertEqual(source_batches(self.ledger,{},5,p),[])
        self.assertEqual(source_batches(self.ledger,self.registry,5,(p[0],p[1][:-1],p[2])),[])
        forged=[replace(p[1][0],evidence_refs=(999,)),*p[1][1:]]
        self.assertEqual(source_batches(self.ledger,self.registry,5,(p[0],forged,p[2])),[])
        add(self.ledger,p[1][0].tool,p[1][0].arguments,"unavailable",error="failed")
        self.assertEqual(source_batches(self.ledger,self.registry,5,p),[])

    def test_typed_validator_obligation_not_overridden(self):
        p=self.planned()
        check=p[1][0]
        groups=tuple((g,h,"M") for g,h in check.read_groups)
        changed=(p[0],[replace(check,condition_groups=groups),*p[1][1:]],p[2])
        result=compare(self.ledger,self.registry,5,changed)
        self.assertEqual(result["status"],"preserve_typed_native_obligation")
        self.assertFalse(result["changed"])

    def test_no_change_to_unrepresented_discovery_or_absent_plan(self):
        self.assertEqual(compare(self.ledger,{},0,None)["status"],"no_plan")
        p=self.planned()
        self.assertEqual(compare(self.ledger,self.registry,5,(p[0],
            [replace(c,role="component_discovery") for c in p[1]],p[2]))["selected_goal"],
            "network_scope_placement")
