import unittest
from candidate_claim_comparison import claim_comparisons,comparison_delta,withdrawal_context
import json
from types import SimpleNamespace as NS

from cdea_online_state import OnlineLedger, MARKER



def candidate(obj,mech,spans):
    return dict(object=obj,mechanism=mech,canonical_status="mapped",
                canonical_identity=mech+"@"+obj,edges=[dict(condition="M",direction="supports",
                    independent_candidate_check="unknown",citations=[
                        dict(observation_sha256=h,start=s,end=e,ref=r) for h,s,e,r in spans])])


class ClaimComparisonTests(unittest.TestCase):
    def setUp(self):
        self.a=candidate("app/sample","cause_a",[("same",2,7,1),("only_a",0,3,2)])
        self.b=candidate("app/sample","cause_b",[("same",4,9,3)])
        self.semantic={"H_proposed":{"a":self.a,"b":self.b}}
        self.values={}

    def test_shared_span_and_different_sources(self):
        row,=claim_comparisons(self.semantic,self.values)
        self.assertEqual(row["axis"],"mechanism")
        self.assertEqual(row["shared_source_refs"],[1,3])
        self.assertEqual(row["overlapping_literal_refs"],[1,3])
        self.assertEqual(row["separately_cited_source_refs"],[[2],[]])
        self.assertIn("not_verified",row["scope"])

    def test_distinct_spans_not_same_fact(self):
        self.b["edges"][0]["citations"][0]["start"]=7
        row,=claim_comparisons(self.semantic,self.values)
        self.assertEqual(row["shared_source_refs"],[1,3])
        self.assertEqual(row["overlapping_literal_refs"],[])

    def test_not_all_candidates_are_competitors(self):
        self.b["object"]="app/other"
        self.assertEqual(claim_comparisons(self.semantic,self.values),[])
        self.b["mechanism"]="cause_a"
        self.b["canonical_identity"]="cause_a@app/other"
        row,=claim_comparisons(self.semantic,self.values)
        self.assertEqual(row["axis"],"location")

    def test_exclude_inactive_or_refuted_claims(self):
        self.values[self.b["canonical_identity"]]={"M":"refuted"}
        self.assertEqual(claim_comparisons(self.semantic,self.values),[])
        self.values={}
        self.b["edges"][0]["independent_candidate_check"]="disagrees"
        self.assertEqual(claim_comparisons(self.semantic,self.values),[])

    def test_delta_does_not_lose_undelivered_changes(self):
        rows=[{"candidates":[str(i),"x"]} for i in range(5)]
        delta,cursor=comparison_delta(rows,{})
        self.assertEqual(len(delta["changed"]),3)
        self.assertEqual(delta["pending"],2)
        delta,cursor=comparison_delta(rows,cursor)
        self.assertEqual(len(delta["changed"]),2)
        self.assertEqual(delta["pending"],0)
        delta,cursor=comparison_delta([],cursor)
        self.assertEqual(len(delta["withdrawn"]),3)
        delta,cursor=comparison_delta([],cursor)
        self.assertEqual(len(delta["withdrawn"]),2)
        self.assertEqual(cursor,{})

    def test_withdrawal_exposes_only_live_independent_local_refs(self):
        a,b = sorted(h["canonical_identity"] for h in self.semantic["H_proposed"].values())
        rows = {a:dict(scope=["captured_route"],validator="snapshot_service",conditions={
                       "L":dict(verdict="refuted",negative=[0,1,99])}),
                b:dict(scope=None,validator="uncovered",conditions={
                       "M":dict(verdict="unknown",negative=[1])})}
        row, = withdrawal_context([[a,b]],rows,{1})
        self.assertEqual(row["status"],"comparison_no_longer_displayed")
        self.assertEqual(row["same_incident"],"unverified")
        self.assertEqual(row["global_exclusion"],"not_inferred")
        e, = row["current_local_counterevidence"]
        self.assertEqual((e["candidate"],e["axis"],e["refs"],e["local_scope"]),
                         (a,"L",[1],["captured_route"]))
        self.assertEqual(withdrawal_context([[a,b]],{},set())[0]["current_local_counterevidence"],[])

    def test_actual_prompt_preserves_scope_of_withdrawn_pair(self):
        ledger=OnlineLedger("demo")
        ledger.append(NS(step_id=1,action_name="GetAlerts",action_input={},
                         observation="fixture observation",error=None))
        acquisition=NS(tools=NS(remaining=5),registry={})
        def project():
            body=ledger.project(acquisition,5,set())
            return json.JSONDecoder().raw_decode(body.split(MARKER,1)[1])[0]
        pair,=claim_comparisons(self.semantic,self.values)
        ledger.state["semantic"]={"claim_comparisons":[pair]}
        self.assertIn("candidate_claim_comparison",project())
        a,b=pair["candidates"]
        ledger.state["semantic"]={"claim_comparisons":[]}
        ledger.state["Q"][b]=dict(scope=["fixture_scope"],validator="fixture_validator",
            conditions={"L":dict(verdict="refuted",negative=[1])})
        packet=project()
        row,=packet["candidate_comparison_withdrawal"]
        self.assertEqual(row["candidates"],[a,b])
        self.assertEqual(row["current_local_counterevidence"][0]["axis"],"L")
        self.assertIn("not a diagnosis",packet["comparison_withdrawal_limit"])
        self.assertNotIn("candidate_comparison_withdrawal",project())
        self.assertEqual(ledger.state["Q"][b]["conditions"]["L"]["verdict"],"refuted")
        self.assertEqual(acquisition.tools.remaining,5)
