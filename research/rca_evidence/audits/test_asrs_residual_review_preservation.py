from copy import deepcopy
import unittest
from focused_numbered_review import SCHEMA
from code_semantic_review import digest
from asrs_residual_review_preservation import preservation_plan


class ResidualPreservationTest(unittest.TestCase):
    def case(self):
        prior=dict(schema="code_comparison_v2",app="demo",
            sources=[dict(ref=-4,lines=[[1,"for {}"]]),dict(ref=-5,lines=[[1,"package demo"]])],
            effects=[dict(id=1,ref=1,text="latency increased",effect_eligible=True)],
            listing_refs=[-2],binding_refs=[-1],candidate_causes=["code_busy_loop"])
        prior["packet_id"]=digest(prior)
        numbered=dict(schema=SCHEMA,lead="C1",
            candidates=[dict(id="C1",root_cause="code_busy_loop",fault_object="app/demo"),
                        dict(id="C2",root_cause="code_missing_parameter",fault_object="app/demo")],
            observations=[dict(step=r,tool=t,status="observed",spans=[dict(id=i,text=s)]) for r,t,i,s in [
                (-4,"GetSourceCode","E1","for {}"),(-5,"GetSourceCode","E2","package demo"),
                (-2,"ListCodeFiles","E3","inventory"),(-1,"GetAppYAML","E4","binding"),
                (1,"GetAlerts","E5","latency increased"),(3,"GetErrorLogs","E6","unseen runtime warning")]])
        reply=dict(packet_id=prior["packet_id"],verdict="code_more_supported",selected_cause="code_busy_loop",
            files=[dict(ref=-4,status="mechanism_indicated",cause="code_busy_loop",line_start=1,line_end=1,reason="explicit loop"),
                   dict(ref=-5,status="no_specific_mechanism",cause=None,line_start=None,line_end=None,reason="ordinary")],
            effect_id=1,effect_quote="latency increased",rationale="bench fixture")
        return prior,numbered,reply

    def test_only_noncritical_covered_span_marked_and_every_rival_preserved(self):
        p,n,r=self.case()
        x=preservation_plan(p,n,r)
        self.assertEqual(x["status"],"partitioned")
        self.assertEqual(x["potential_compaction_span_ids"],["E2"])
        self.assertEqual(x["protected_native_review_span_ids"],["E1","E3","E4","E5","E6"])
        self.assertEqual(x["candidate_catalogue"],n["candidates"])
        self.assertFalse(x["acceptance_authorized"])
        self.assertFalse(x["actual_prompt_modified"])

    def test_changed_lead_and_bad_quote_fall_back(self):
        p,n,r=self.case()
        self.assertEqual(preservation_plan(p,dict(n,lead="C2"),r)["status"],"comparison_does_not_match_numbered_lead")
        self.assertEqual(preservation_plan(p,n,dict(r,effect_quote="invented"))["status"],
                         "no_complete_positive_source_effect_comparison")

    def test_missing_critical_receipt_does_not_offer_reduction(self):
        p,n,r=self.case()
        q=deepcopy(n)
        q["observations"]=[o for o in q["observations"] if o["step"]!=-1]
        x=preservation_plan(p,q,r)
        self.assertEqual(x["status"],"critical_comparison_receipt_not_displayed_in_numbered_context")
        self.assertNotIn("potential_compaction_span_ids",x)

    def test_covered_text_of_critical_receipt_is_protected_even_for_extra_excerpt(self):
        p,n,r=self.case()
        q=deepcopy(n)
        q["observations"][0]["spans"].append(dict(id="E7",text="for"))
        self.assertIn("E7",preservation_plan(p,q,r)["protected_native_review_span_ids"])

if __name__=="__main__":
    unittest.main()
