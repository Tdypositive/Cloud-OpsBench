import unittest
from history_step_audit import native_prefix,baseline_receipts,GENERAL


def step(kind,name=None,args=None,raw=None,error=None):
    return {"action_type":kind,"action_name":name,"action_input":args,
            "observation":raw,"error":error}


class HistoryStepAuditTest(unittest.TestCase):
    def test_general_warning_before_next_step_and_no_raw_export(self):
        steps=[step("internal","Other",{"private":"secret"}) for _ in range(7)]
        r=native_prefix({"steps":steps})
        self.assertEqual(r["counts"]["general_only_warnings_before_next_native_step"],1)
        self.assertEqual(r["witnesses"][0]["index"],6)
        self.assertIn(GENERAL,r["witnesses"][0]["flags"])
        self.assertNotIn("secret",str(r))
        self.assertEqual(r["longest_no_novel_native_receipt_streak"],7)

    def test_new_receipt_resets_but_duplicate_does_not(self):
        read=step("tool","GetAlerts",{},"observed content")
        steps=[read]+[step("internal","Other") for _ in range(5)]+[read,step("internal","Other")]
        r=native_prefix({"steps":steps})
        self.assertEqual(r["counts"]["novel_native_receipts"],1)
        self.assertEqual(r["counts"]["witness_duplicate_native_receipt"],1)
        self.assertEqual(r["counts"]["general_only_warnings_before_next_native_step"],1)
        self.assertEqual(baseline_receipts({"steps":steps})["full_exact_repeats"],1)

    def test_terminal_warning_not_next_request(self):
        r=native_prefix({"steps":[step("internal","Other") for _ in range(6)]})
        self.assertEqual(r["counts"]["terminal_warning_only"],1)
        self.assertNotIn("warnings_before_next_native_step",r["counts"])

    def test_specific_and_candidate_transition_are_structural(self):
        def draft(c):
            return step("submit","Submit",{"top_3_predictions":[{"rank":1,"root_cause":c,"fault_object":"private"}]})
        r=native_prefix({"steps":[step("invalid",error="bad"),step("invalid",error="bad"),
            draft("a"),draft("b"),draft("b")]})
        self.assertEqual(r["counts"]["specific_warnings_before_next_native_step"],1)
        self.assertEqual(r["counts"]["witness_rank_one_changed"],1)
        self.assertEqual(r["counts"]["witness_rank_one_repeated"],1)
        self.assertNotIn("private",str(r))


if __name__=="__main__":
    unittest.main()
