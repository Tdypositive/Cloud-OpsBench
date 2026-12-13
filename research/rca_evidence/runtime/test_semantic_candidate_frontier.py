import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from pydantic import BaseModel
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
from semantic_candidate_frontier import candidate_frontier,frontier_key
from semantic_fact_proposals import admit
from semantic_candidate_check import public_catalog
from test_asrs_code_defect import add,listing,manifest


class AppArgs(BaseModel):
    app_name: str


class ResourceArgs(BaseModel):
    namespace: str
    resource_type: str
    name: str


class CandidateFrontierTests(unittest.TestCase):
    def setUp(self):
        self.catalog=public_catalog("- code_busy_loop (Requires Target: APP): loop",
                                    [],["demo","other"],["boutique"])
        self.ledger=OnlineLedger("boutique",candidate_catalog=self.catalog)
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        self.registry={"GetAppYAML":NS(args_schema=AppArgs),"DescribeResource":NS(args_schema=ResourceArgs)}
        self.tools=NS(remaining=2)
        self.acq=NativeCDEA(self.ledger,self.tools,self.registry,None,{})
        self.identity="code_busy_loop@app/demo"

    def propose(self,obj="app/demo",direction="supports"):
        e=self.ledger.entries[0]
        row=dict(object=obj,mechanism="code_busy_loop",interpretation="tentative candidate",
                 condition="M",direction=direction,citations=[dict(ref=1,quote="main.go")])
        p,error=admit(row,{1:(e,self.ledger.raw(1))})
        self.assertIsNone(error)
        self.ledger.update_semantics([p])

    def test_only_validator_declared_identity_options(self):
        self.assertEqual(candidate_frontier(self.ledger,self.registry,2),[])
        self.propose()
        rows=candidate_frontier(self.ledger,self.registry,2)
        self.assertEqual({r["tool"] for r in rows},{"GetAppYAML","DescribeResource"})
        for r in rows:
            self.assertEqual(r["goals"],[dict(candidate=self.identity,condition="B")])
            self.assertEqual(r["basis_refs"],[1])
            self.assertEqual(r["minimum_batch_reads"],1)
        self.assertEqual(self.ledger.state["V"][self.identity]["M"],"unknown")

    def test_no_unregistered_foreign_or_refutation_only_offer(self):
        self.propose("app/other")
        self.propose(direction="refutes")
        self.assertEqual(candidate_frontier(self.ledger,self.registry,2),[])
        self.propose()
        self.assertEqual(candidate_frontier(self.ledger,{},2),[])
        self.assertEqual(candidate_frontier(self.ledger,self.registry,0),candidate_frontier(self.ledger,self.registry,2))

    def test_attempted_and_satisfied_gap_not_reoffered(self):
        self.propose()
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},"",error="unavailable")
        self.assertNotIn("GetAppYAML",{r["tool"] for r in candidate_frontier(self.ledger,self.registry,2)})
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        self.assertEqual(candidate_frontier(self.ledger,self.registry,2),[])

    def test_conflicting_source_withdraws_candidate(self):
        self.propose()
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing().replace("main.go","new.go"))
        self.assertEqual(candidate_frontier(self.ledger,self.registry,2),[])
        self.assertEqual(frontier_key(self.ledger),())

    def test_fallback_cache_reacts_to_candidate_without_new_receipt(self):
        with patch.object(self.acq,"_plan",return_value=(None,0)), \
             patch("cdea_dependency_plan.dependency_plan",return_value={"wire":None}):
            self.assertEqual(self.acq.material_frontier()["admitted_options"],[])
            self.propose()
            result=self.acq.material_frontier()
            self.assertEqual(len(result["admitted_options"]),2)
            self.assertEqual(result["admitted_options"][0]["role"],"semantic_candidate_gap_advice")
            self.assertEqual(len(self.ledger.entries),1)
            self.assertEqual(self.tools.remaining,2)

    def test_existing_conditional_path_not_overridden(self):
        self.propose()
        path=dict(wire=dict(tool="Existing",arguments={}),basis_refs=[1],comparison_goal="existing")
        with patch.object(self.acq,"_plan",return_value=(None,0)), \
             patch("cdea_dependency_plan.dependency_plan",return_value=path):
            result=self.acq.material_frontier()
            self.assertEqual(result["admitted_options"],[])
            self.assertEqual(result["conditional_comparison_option"]["tool"],"Existing")

    def test_feedback_only_when_candidate_verdict_changes(self):
        self.propose()
        acq=NS(registry=self.registry,tools=self.tools)
        first=self.ledger.project(acq,4,set())
        self.assertIn("semantic_candidate_updates",first)
        self.assertIn(self.identity,first)
        self.assertNotIn("semantic_candidate_updates",self.ledger.project(acq,3,set()))
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        self.assertIn("semantic_candidate_updates",self.ledger.project(acq,2,set()))
