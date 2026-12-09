import unittest
from types import SimpleNamespace
from native_feedback import HeldFeedback,MARKER,FORMAT_MARKER,SCOPE,invalid_reason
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

    def test_other_feedback_remains_one_shot(self):
        self.feedback.render(self.state,self.ledger,self.events,{"reason":"candidate repair"})
        self.assertEqual(self.feedback.render(self.state,self.ledger,self.events,None),"")
