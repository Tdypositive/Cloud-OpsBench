from copy import deepcopy
import unittest
from evidence_ledger import EvidenceLedger
from asrs_code_defect import code_conditions
from code_semantic_review import prepare_packet,validate_response
from asrs_source_only_stop import terminal_source_assessment
from test_asrs_code_defect import add,listing,manifest

class TerminalSourceAssessmentTests(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo\nfunc f() { for {} }")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        add(self.ledger,"GetAlerts",{},"No active metric anomalies detected at this time.")
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},"{}")
        add(self.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},"[]")
        self.c,self.i=code_conditions(self.ledger,{"root_cause":"code_busy_loop","fault_object":"app/demo"},observable=True)
        self.packet=prepare_packet(self.ledger,self.c,self.i,source_only=True)["packet"]
        self.gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
            "proposed":self.c.identity,"observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
        self.plan={"selected":None}
        self.reach={"state":"declared_native_path_limit","groups":[],"material_competition_pending":False}

    def review(self,cause):
        return validate_response(self.packet,{"packet_id":self.packet["packet_id"],"verdict":"undetermined",
            "selected_cause":None,"effect_id":None,"effect_quote":None,"rationale":"Fixture source-only indication.",
            "files":[{"ref":s["ref"],"status":"mechanism_indicated" if s["path"]=="main.go" and cause else "no_specific_mechanism",
                      "cause":cause if s["path"]=="main.go" else None,
                      "line_start":2 if s["path"]=="main.go" and cause else None,
                      "line_end":2 if s["path"]=="main.go" and cause else None,"reason":"Fixture."} for s in self.packet["sources"]]})

    def assess(self,review,**kw):
        return terminal_source_assessment(self.ledger,self.c,self.i,kw.get("gate",self.gate),kw.get("plan",self.plan),review,kw.get("reach",self.reach))

    def test_three_grades_never_accept(self):
        for cause,expected in (("code_busy_loop","source_consistent_effect_unverified"),
                              ("code_artificial_delay","source_disagreement_effect_unverified"),
                              (None,"source_mechanism_unidentified")):
            with self.subTest(cause=cause):
                outcome=self.assess(self.review(cause))
                self.assertEqual(outcome["grade"],expected)
                self.assertFalse(outcome["native_acceptance_authorized"])
                self.assertEqual(outcome["official_outcome"],"abstain")
                self.assertEqual([self.c.conditions[k] for k in "MLX"],["unknown"]*3)

    def test_completed_followups_keep_nonaccepting_classification(self):
        review=self.review("code_busy_loop")
        receipt=self.ledger.entries[-1]
        followups=[{"status":"read","receipt":receipt}]
        outcome=terminal_source_assessment(self.ledger,self.c,self.i,self.gate,
            self.plan,review,self.reach,strict_followups=followups)
        self.assertEqual(outcome["grade"],"source_consistent_effect_unverified")
        self.assertFalse(outcome["native_acceptance_authorized"])
        self.assertEqual(outcome["official_outcome"],"abstain")

    def test_unverified_or_failed_followups_do_not_classify(self):
        review=self.review("code_busy_loop")
        receipt=self.ledger.entries[-1]
        for followups in ([{"status":"budget"}],[{"status":"no_new_read"}],
                          [{"status":"read"}],[{"status":"read","receipt":receipt|{"step":99999}}],
                          [{"status":"read","receipt":receipt|{"error":"failure"}}]):
            with self.subTest(followups=followups):
                self.assertIsNone(terminal_source_assessment(self.ledger,self.c,self.i,
                    self.gate,self.plan,review,self.reach,strict_followups=followups))

    def test_pending_actions_competition_and_budget_block_grade(self):
        r=self.review("code_busy_loop")
        for key,value in (("material_rivals",["rival"]),("conflicting_candidates",["rival"]),
                          ("blocked_by","budget"),("decision","accept"),("next_action",{"tool":"GetAlerts"})):
            self.assertIsNone(self.assess(r,gate=self.gate|{key:value}))
        self.assertIsNone(self.assess(r,plan={"selected":"action"}))
        for state in ("reachable","budget_blocked","no_admitted_complete_batch"):
            self.assertIsNone(self.assess(r,reach=self.reach|{"state":state}))
        self.assertIsNone(self.assess(r,reach=self.reach|{"material_competition_pending":True}))

    def test_stale_or_incomplete_or_forged_review_rejected(self):
        r=self.review("code_busy_loop")
        for change in ({"packet_id":"stale"},{"unknown_source_count":1},{"effect_ref":7},
                       {"native_acceptance_authorized":True},{"status":"semantic_review_incomplete_response"}):
            self.assertIsNone(self.assess(r|change))
        bad=deepcopy(r)
        bad["code_indications"][0]["source_span_sha256"]="forged"
        self.assertIsNone(self.assess(bad))
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},'{"total_log_count":1,"total_errors":1,"patterns":[{"count":1,"sample":"error"}]}')
        self.assertIsNone(self.assess(r))

if __name__=="__main__":
    unittest.main()
