from copy import deepcopy
import unittest

from asrs_review_residual_evidence import classify
from code_semantic_review import digest
from focused_numbered_review import SCHEMA


class ResidualEvidenceTest(unittest.TestCase):
    def context(self):
        prior=dict(schema="code_comparison_v2",app="fixture",
            sources=[dict(ref=-4,lines=[[1,"operation x"],[2,"return a"]])],
            effects=[dict(ref=1,text="service impact")],
            binding_refs=[-1],listing_refs=[-2])
        prior["packet_id"]=digest(prior)
        rows=[dict(step=-4,tool="GetSourceCode",status="observed",spans=[{"id":"E0.0","text":"return a"}]),
              dict(step=1,tool="GetAlerts",status="observed",spans=[{"id":"E1.0","text":"service impact"},
                       {"id":"E1.1","text":"additional symptom context"}]),
              dict(step=-1,tool="GetAppYAML",status="observed",spans=[{"id":"E2.0","text":"bound object"}]),
              dict(step=2,tool="GetOtherContext",status="observed",spans=[{"id":"E3.0","same_text_as":"E0.0"}])]
        return prior,dict(schema=SCHEMA,lead="C1",observations=rows,candidates=[{"id":"C1"},{"id":"C2"}])

    def test_no_draft_approval_and_exact_same_ref_partition(self):
        r=classify(*self.context())
        self.assertEqual(r["status"],"partitioned")
        self.assertFalse(r["acceptance_authorized"])
        self.assertEqual(r["residual_ids"],["E1.1","E2.0","E3.0"])
        self.assertEqual([x["coverage"] for x in r["rows"]],
             ["covered_same_receipt_text","covered_same_receipt_text",
              "additional_text_of_known_receipt","additional_text_of_known_receipt","additional_receipt"])

    def test_never_drop_a_raw_gap_after_scope_metadata(self):
        prior,numbered=self.context()
        numbered["observations"].append(dict(step=-2,tool="ListCodeFiles",status="observed",
                                              spans=[{"id":"E4.0","same_text_as":"E1.0"}]))
        self.assertIn("E4.0",classify(prior,numbered)["residual_ids"])

    def test_unsupported_or_tampered_context_fails_closed(self):
        prior,numbered=self.context()
        for mutant in [dict(prior,schema=3),dict(prior,app="different object"),None]:
            with self.subTest(mutant=mutant):
                self.assertNotEqual(classify(mutant,numbered)["status"],"partitioned")
        x=deepcopy(numbered)
        x["observations"][-1]["spans"][0]["same_text_as"]="nonexistent"
        self.assertEqual(classify(prior,x)["status"],"malformed_evidence_spans")

    def test_invalid_candidate_constraints_dont_fake_empty_residual(self):
        prior,numbered=self.context()
        r=classify(prior,dict(numbered,lead="missing"))
        self.assertEqual(r["status"],"malformed_candidate_catalogue")
        self.assertNotIn("residual_ids",r)

if __name__=="__main__":
    unittest.main()
