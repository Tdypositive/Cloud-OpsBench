import unittest
from types import SimpleNamespace
from native_progress import NativeProgress,guidance,MARKER

class NativeProgressTest(unittest.TestCase):
    def setUp(self):
        self.state=SimpleNamespace(history=[])
        self.ledger=SimpleNamespace(entries=[])
        self.progress=NativeProgress()
        self.assertIsNone(self.progress.update(self.state,self.ledger))

    def add(self,kind,name,args=None,error=None):
        self.state.history.append(SimpleNamespace(action_type=kind,action_name=name,
                                                   action_input=args or {},error=error))
        return self.progress.update(self.state,self.ledger)

    def skill(self,name):
        return self.add("internal","SelectSymptom",{"symptom_id":name})

    def test_skill_cycle_not_a_stop(self):
        self.assertIsNone(self.skill("a"))
        self.assertIsNone(self.skill("b"))
        warning=self.skill("a")
        self.assertEqual(warning,"repeated_symptom_selection_without_new_evidence")
        self.assertIn(MARKER,guidance(warning))
        self.assertIn("not a stopping condition",guidance(warning))

    def test_new_receipt_resets_cycle(self):
        self.skill("a")
        self.assertIsNotNone(self.skill("a"))
        self.ledger.entries.append({"status":"observed","error":None,"tool":"GetAlerts",
                                     "args":{},"observation_sha256":"new"})
        self.assertIsNone(self.progress.update(self.state,self.ledger))
        self.assertIsNone(self.skill("a"))

    def test_invalid_and_repeated_failed_requests(self):
        self.assertIsNone(self.add("invalid",None,error="bad format"))
        self.assertEqual(self.add("invalid",None,error="bad format"),"repeated_invalid_diagnostic_output")
        self.assertIsNone(self.add("tool","DescribeResource",{"name":"a"},error="missing"))
        self.assertIsNone(self.add("tool","DescribeResource",{"name":"b"},error="missing"))
        self.assertEqual(self.add("tool","DescribeResource",{"name":"a"},error="missing"),
                         "repeated_failed_request_without_new_evidence")

    def test_internal_success_is_not_new_evidence(self):
        self.skill("a")
        self.add("internal","ReuseObservation")
        self.assertEqual(self.skill("a"),"repeated_symptom_selection_without_new_evidence")

if __name__=="__main__":
    unittest.main()
