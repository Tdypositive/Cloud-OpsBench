import unittest
import json
from pre_submit_audit import summarize


class PreSubmitAuditTest(unittest.TestCase):
    def test_repeat_and_missing_observation_without_raw_export(self):
        marker="private_marker"
        tool={"action_type":"tool","action_name":"DescribeResource","action_input":{"name":marker,"resource_type":"pod"},"observation":marker}
        alias=dict(tool,action_input={"name":marker,"resource_type":"pods"})
        bad={"action_type":"invalid","error":marker}
        unknown=dict(tool,observation="")
        final={"action_name":"Submit","action_type":"submit","action_input":{"candidate":marker}}
        journal=[{"status":"received","finish_reason":"length","prompt_sha256":marker,"text":marker},
                 {"status":"received","finish_reason":"stop","prompt_sha256":marker},
                 {"status":marker,"finish_reason":marker}]
        out=summarize({"steps":[tool,alias,bad,unknown,final,tool]},journal)
        self.assertNotIn(marker,json.dumps(out))
        self.assertTrue(out["first_submit_attempt_seen"])
        self.assertEqual(out["pre_submit_counts"],{"steps":4,"tool_steps":3,"tool_observed":2,
            "new_observed_receipts":1,"repeated_tool_identity":2,"repeated_observed_receipts":1,
            "invalid_or_non_tool_steps":1,"tool_unknown":1})
        self.assertEqual(out["longest_without_new_observed_receipt"],3)
        self.assertEqual(out["whole_run_finish_reasons"],{"length":1,"stop":1,"other":1})
        self.assertEqual(out["whole_run_repeated_prompt_count"],1)

    def test_missing_trace_not_evidence_of_progress(self):
        out=summarize(None,[])
        self.assertFalse(out["trace_present"])
        self.assertFalse(out["journal_present"])
        self.assertIsNone(out["whole_run_repeated_prompt_count"])
        self.assertFalse(out["first_submit_attempt_seen"])


if __name__=="__main__":
    unittest.main()
