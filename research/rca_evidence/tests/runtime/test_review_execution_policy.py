import unittest

from review_execution_policy import failure_status,review_parameters


class ReviewExecutionPolicyTest(unittest.TestCase):
    def test_qwen_review_preserves_default_thinking_and_larger_budget(self):
        source={"model":"qwen3.8-flash","temperature":0,"max_completion_tokens":16384,
                "extra_body":{"enable_thinking":False},"response_format":{"type":"json_object"}}
        actual=review_parameters(source,source["model"],False)
        self.assertNotIn("extra_body",actual)
        self.assertFalse(source["extra_body"]["enable_thinking"])
        self.assertEqual(actual["max_completion_tokens"],16384)
        self.assertEqual(actual,{k:v for k,v in source.items() if k!="extra_body"})
        self.assertIs(review_parameters(source,source["model"],True)["extra_body"]["enable_thinking"],False)

    def test_no_override_for_other_provider_without_opt_in(self):
        p={"extra_body":{"enable_thinking":False},"temperature":0}
        self.assertEqual(review_parameters(p,"other-model",False),{"temperature":0})
        self.assertIs(review_parameters(p,"other-model",True)["extra_body"]["enable_thinking"],False)

    def test_execution_failure_is_distinct_from_valid_uncertainty(self):
        for status in ("semantic_review_incomplete_response","semantic_review_invalid_response"):
            self.assertEqual(failure_status({"status":status}),"format_incomplete")
        for status in ("semantic_review_provider_failure","semantic_review_dispatch_unresolved"):
            self.assertEqual(failure_status({"status":status}),"run_failure")
        for status in ("structurally_valid_code_assessment","structurally_valid_semantic_assessment",
                       "no_positive_scoped_effect","semantic_review_evidence_changed","displayed_source_scope_incomplete"):
            self.assertIsNone(failure_status({"status":status}))
        self.assertIsNone(failure_status(None))

if __name__=="__main__":
    unittest.main()
