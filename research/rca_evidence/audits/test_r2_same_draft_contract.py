import unittest
from r2_same_draft_contract import assess,FORMAT,TREATMENT

LEAD={"root_cause":"fixture_old","fault_object":"app/synthetic"}
OTHER={"root_cause":"fixture_alternative","fault_object":"app/synthetic"}
def case(score=0):
    shared=dict(paired_prefix_sha256="c"*64,paired_draft_sha256="b"*64,paired_receipts_sha256="a"*64,
         first_draft_lead=LEAD,first_draft_native_format_valid=True,post_fork_additional_receipts=0)
    c=dict(shared,profile=FORMAT,native_status="accept",native_submit_verified=True,final_lead=LEAD,official_jra=score)
    t=dict(shared,profile=TREATMENT,native_status="accept",native_submit_verified=True,final_lead=OTHER,official_jra=1)
    return c,t

class ContractTest(unittest.TestCase):
    def test_exact_first_draft_real_switch(self):
        c,t=case()
        r=assess(c,t,origin="real_archival")
        self.assertTrue(r["paired"])
        self.assertEqual(r["paired_official_jra_delta"],1)
        self.assertEqual(r["transition"],"incorrect_to_correct_native_submission")
        self.assertFalse(r["accuracy_gain_inferred"])

    def test_abstention_is_not_correction(self):
        c,t=case()
        t.update(native_status="abstain",final_lead=None,native_submit_verified=False,official_jra=None)
        r=assess(c,t,origin="real_archival")
        self.assertEqual(r["transition"],"incorrect_draft_withheld_not_a_scored_correction")
        self.assertIsNone(r["paired_official_jra_delta"])

    def test_simulated_match_no_formal_delta(self):
        c,t=case()
        r=assess(c,t,origin="simulated")
        self.assertIsNone(r["paired_official_jra_delta"])
        self.assertFalse(r["official_scoring_allowed_from_this_audit"])

    def test_actual_new_receipts_mark_evidence_acquisition_confound(self):
        c,t=case()
        r=assess(c,dict(t,post_fork_additional_receipts=1),origin="real_prospective")
        self.assertFalse(r["controlled_stop_evidence_only"])
        self.assertEqual(r["phase"],"after_new_receipts")

    def test_mutated_prefix_draft_or_scope_are_not_paired(self):
        c,t=case()
        for k in ("paired_prefix_sha256","paired_draft_sha256","paired_receipts_sha256"):
            with self.subTest(k=k):
                r=assess(c,dict(t,**{k:"9"*64}),origin="real_prospective")
                self.assertFalse(r["paired"])

    def test_execution_failure_has_no_accuracy_delta_or_prediction(self):
        c,t=case(1)
        t.update(native_status="format_incomplete",final_lead=None,native_submit_verified=False,official_jra=None)
        r=assess(c,t,origin="real_archival")
        self.assertEqual(r["transition"],"incomplete_treatment_format_incomplete")
        self.assertIsNone(r["paired_official_jra_delta"])
        t["final_lead"]=OTHER
        self.assertFalse(assess(c,t,origin="real_archival")["paired"])

    def test_same_prediction_but_scores_differ_is_diagnostic_inconsistency(self):
        c,t=case()
        r=assess(c,dict(t,final_lead=LEAD),origin="real_archival")
        self.assertEqual(r["transition"],"audit_inconsistent_same_lead_different_official_score")
        self.assertIsNone(r["paired_official_jra_delta"])

if __name__=="__main__":
    unittest.main()
