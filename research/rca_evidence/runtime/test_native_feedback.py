import unittest
from types import SimpleNamespace
from native_feedback import HeldFeedback,MARKER,FORMAT_MARKER,SCOPE,REPAIR_MARKER,invalid_reason
from evidence_ledger import EvidenceLedger

class HeldFeedbackTest(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("demo")
        self.state=SimpleNamespace(history=[])
        self.events=[{"lead_candidate":{"root_cause":"some_other_cause","fault_object":"app/demo"}}]
        self.pending={"scope":SCOPE,"reason":"held","evidence_obligations":[{"condition":"B"}],
                      "unresolved_local_conditions":["B"]}
        self.feedback=HeldFeedback()

    def test_persists_after_invalid_and_ordinary_action_until_new_submit(self):
        self.assertIn("## ASRS diagnostic feedback",self.feedback.render(self.state,self.ledger,self.events,self.pending))
        self.state.history.append(SimpleNamespace(action_type="invalid",error="Expected exactly one Action and Action Input block"))
        prompt=self.feedback.render(self.state,self.ledger,self.events,None)
        self.assertIn(MARKER,prompt)
        self.assertIn(FORMAT_MARKER,prompt)
        self.state.history.append(SimpleNamespace(action_type="internal",error=None))
        prompt=self.feedback.render(self.state,self.ledger,self.events,None)
        self.assertIn(MARKER,prompt)
        self.assertNotIn(FORMAT_MARKER,prompt)
        self.events.append({"decision":"continue"})
        self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")

    def test_no_prior_hold_no_intervention_and_provider_failure_not_format(self):
        self.state.history.append(SimpleNamespace(action_type="invalid",error="ModelRunner error: transport"))
        self.assertEqual(self.feedback.render(self.state,self.ledger,[],None),"")
        self.assertIsNone(invalid_reason(self.state.history[-1]))
        self.assertEqual(invalid_reason(SimpleNamespace(action_type="invalid",error="Action Input is not a valid object: x")),"invalid_json_object")

    def test_new_receipt_marks_previous_obligation_historical(self):
        self.feedback.render(self.state,self.ledger,self.events,self.pending)
        self.ledger.append(SimpleNamespace(step_id=1,action_name="GetAlerts",action_input={},observation="observed anomaly",error=None))
        prompt=self.feedback.render(self.state,self.ledger,self.events,None)
        self.assertIn('"observations_changed_since_hold": true',prompt)
        self.assertIn("previous_hold_not_new_acceptance_or_tool_selection",prompt)

    def test_code_identity_remains_prerequisite_until_verified(self):
        import json
        from test_asrs_code_defect import add,listing,manifest
        from native_feedback import local_facts
        proposal={"root_cause":"code_busy_loop","fault_object":"app/demo"}
        self.events=[{"lead_candidate":proposal}]
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        self.feedback.render(self.state,self.ledger,self.events,self.pending)
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        prompt=self.feedback.render(self.state,self.ledger,self.events,None)
        facts=local_facts(self.ledger,proposal)
        self.assertEqual(facts["prerequisite_state"],"object_identity_unresolved")
        self.assertEqual(facts["source_scope"],"all_listed_sources_observed")
        self.assertIn("object_identity_unresolved",prompt)
        self.assertNotIn("GetAppYAML",prompt)
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest(namespace="demo"))
        prompt=self.feedback.render(self.state,self.ledger,self.events,None)
        self.assertNotIn("object_identity_unresolved",prompt)
        self.assertIn("no_positive_scoped_effect",prompt)
        add(self.ledger,"GetErrorLogs",{"namespace":"demo","service_name":"demo"},
            json.dumps({"total_log_count":2,"total_errors":1,"patterns":[{"count":1,"sample":"request failed"}]}))
        facts=local_facts(self.ledger,proposal)
        self.assertEqual(facts["prerequisite_state"],"semantic_inputs_ready_not_acceptance")
        self.assertEqual(facts["conditions"],dict(B="supported",M="unknown",L="unknown",X="unknown"))

    def test_performance_current_prerequisites_are_refreshed(self):
        from test_performance_semantic_review import SemanticReviewTest
        from native_feedback import local_facts
        ledger,c,info=SemanticReviewTest().fixture()
        facts=local_facts(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"})
        self.assertEqual(facts["semantic_input_status"],"ready_for_semantic_review")
        self.assertEqual(facts["prerequisite_state"],"semantic_inputs_ready_not_acceptance")
        self.assertEqual(facts["conditions"],dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertIsNone(local_facts(ledger,{"root_cause":"some_other_cause","fault_object":"app/app"}))

    def comparison(self):
        self.events=[dict(lead_candidate=dict(root_cause="code_a",fault_object="app/demo"),
                         review_phase="deferred_semantic_candidate_revision")]
        alt=dict(candidate="code_b@app/demo",packet_id="9"*64,effect_ref=1,
                 source_indications=[dict(ref=2,line_start=1,line_end=2)],native_acceptance_authorized=False)
        self.events[-1]["semantic_redraft"]=dict(alt)
        self.events[-1]["performance_semantic_shadow"]=dict(status="structurally_valid_code_assessment",
              comparative_verdict="code_more_supported",selected_cause="code_b",packet_id=alt["packet_id"],
              native_acceptance_authorized=False)
        return dict(reason="The comparison suggested revising",semantic_alternative=alt)

    def invalidate(self):
        self.state.history.append(SimpleNamespace(action_type="invalid",
                  error="Expected exactly one Action and Action Input block"))

    def test_verified_repair_survives_unexecuted_invalid_output(self):
        p=self.comparison()
        original=self.feedback.render(self.state,self.ledger,self.events,p)
        self.assertIn("semantic_alternative",original)
        self.assertNotIn(REPAIR_MARKER,original)
        self.invalidate()
        repeated=self.feedback.render(self.state,self.ledger,self.events,None)
        self.assertIn(REPAIR_MARKER,repeated)
        self.assertIn(FORMAT_MARKER,repeated)
        self.assertIn("code_b@app/demo",repeated)
        self.assertIn("not_new_evidence_or_approval",repeated)

    def test_changed_receipt_clears_repair_context(self):
        p=self.comparison()
        self.feedback.render(self.state,self.ledger,self.events,p)
        self.ledger.append(SimpleNamespace(step_id=1,action_name="GetAlerts",action_input={},
                           observation="new information",error=None))
        self.invalidate()
        self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")

    def test_new_draft_retires_repair(self):
        self.feedback.render(self.state,self.ledger,self.events,self.comparison())
        self.events.append(dict(decision="continue"))
        self.invalidate()
        self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")

    def test_successful_action_or_provider_error_do_not_revive_repair(self):
        for kind,error in [("internal",None),("invalid","ModelRunner error: transport")]:
            with self.subTest(kind=kind):
                self.feedback=HeldFeedback()
                self.feedback.render(self.state,self.ledger,self.events,self.comparison())
                self.state.history.append(SimpleNamespace(action_type=kind,error=error))
                self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")
                self.invalidate()
                self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")

    def test_nonmatching_packet_or_invalid_assessment_is_one_shot(self):
        for field,new in [("packet_id","8"*64),("comparative_verdict","undetermined"),
                          ("selected_cause","code_a"),("native_acceptance_authorized",True)]:
            with self.subTest(field=field):
                self.feedback=HeldFeedback()
                p=self.comparison()
                self.events[-1]["performance_semantic_shadow"][field]=new
                self.feedback.render(self.state,self.ledger,self.events,p)
                self.invalidate()
                self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")

    def test_other_feedback_remains_one_shot(self):
        self.feedback.render(self.state,self.ledger,self.events,{"reason":"candidate repair"})
        self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")
