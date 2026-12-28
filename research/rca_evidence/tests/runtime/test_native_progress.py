import unittest
from types import SimpleNamespace
from native_progress import NativeProgress,guidance,MARKER,NO_PROGRESS_INTERVAL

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

    def test_mixed_stagnation_not_limited_to_exact_repetition(self):
        actions=[("invalid",None,{},"bad format"),
                 ("internal","SelectSymptom",{"symptom_id":"a"},None),
                 ("tool","DescribeResource",{"name":"a"},"missing"),
                 ("internal","SelectSymptom",{"symptom_id":"b"},None),
                 ("tool","DescribeResource",{"name":"b"},"missing"),
                 ("internal","ReuseObservation",{},None)]
        self.assertEqual(len(actions),NO_PROGRESS_INTERVAL)
        for action in actions[:-1]:
            self.assertIsNone(self.add(*action))
        warning=self.add(*actions[-1])
        self.assertEqual(warning,"extended_investigation_without_new_evidence")
        self.assertIn("not a stopping condition",guidance(warning))
        self.assertEqual(self.add("internal","ReuseObservation"),
                         "extended_investigation_without_new_evidence")

    def test_identical_receipt_does_not_reset_general_interval(self):
        receipt={"status":"observed","error":None,"tool":"GetAlerts",
                 "args":{},"observation_sha256":"same"}
        self.ledger.entries.append(receipt)
        self.assertIsNone(self.progress.update(self.state,self.ledger))
        for i in range(NO_PROGRESS_INTERVAL):
            self.ledger.entries.append(dict(receipt))
            warning=self.add("internal","ReuseObservation")
            if i==0:
                self.assertIsNone(warning)
            elif i<NO_PROGRESS_INTERVAL-1:
                self.assertEqual(warning,"repeated_receipt_reuse_without_new_evidence")
        self.assertEqual(warning,"extended_investigation_without_new_evidence")

    def test_novel_evidence_resets_general_interval(self):
        for i in range(NO_PROGRESS_INTERVAL-1):
            warning=self.add("internal","ReuseObservation")
            self.assertEqual(warning,None if i==0 else "repeated_receipt_reuse_without_new_evidence")
        self.ledger.entries.append({"status":"observed","error":None,"tool":"GetAlerts",
                                    "args":{},"observation_sha256":"new"})
        self.assertIsNone(self.add("tool","GetAlerts"))
        for i in range(NO_PROGRESS_INTERVAL-1):
            warning=self.add("internal","ReuseObservation")
            self.assertEqual(warning,None if i==0 else "repeated_receipt_reuse_without_new_evidence")
        self.assertEqual(self.add("internal","ReuseObservation"),
                         "extended_investigation_without_new_evidence")

    def test_reuse_warning_and_persistent_stall_do_not_require_consecutive_reuse(self):
        self.assertIsNone(self.add("internal","ReuseObservation"))
        self.assertIsNone(self.add("internal","SelectSymptom",{"symptom_id":"a"}))
        warning=self.add("internal","ReuseObservation")
        self.assertEqual(warning,"repeated_receipt_reuse_without_new_evidence")
        self.assertIn("not a tool to call",guidance(warning))
        self.assertIn("not a stopping condition",guidance(warning))
        for _ in range(3):
            warning=self.add("internal","other")
        self.assertEqual(warning,"extended_investigation_without_new_evidence")
        for _ in range(5):
            self.assertEqual(self.add("internal","other"),warning)
        self.ledger.entries.append({"status":"observed","error":None,"tool":"GetAlerts",
                                    "args":{},"observation_sha256":"new"})
        self.assertIsNone(self.progress.update(self.state,self.ledger))
        self.assertIsNone(self.add("internal","ReuseObservation"))

if __name__=="__main__":
    unittest.main()
