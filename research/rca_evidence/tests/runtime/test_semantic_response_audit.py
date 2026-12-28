"""Check the rejection audit against the unchanged frozen validator."""
import json
import unittest
from copy import deepcopy

from semantic_response_audit import diagnose
from performance_semantic_review import validate_response
import test_performance_semantic_review


class SemanticResponseAuditTest(unittest.TestCase):
    def setUp(self):
        self.fixture=test_performance_semantic_review.SemanticReviewTest()
        self.packet=self.fixture.packet()

    def reasons(self, answer):
        row={"status":"received","finish_reason":"stop","text":json.dumps(answer)}
        reasons=diagnose(self.packet,row)
        self.assertEqual(reasons==["valid"],validate_response(self.packet,answer) is not None)
        return reasons

    def test_valid_and_identity_errors(self):
        answer=self.fixture.answer(self.packet)
        self.assertEqual(self.reasons(answer),["valid"])
        self.assertIn("packet_identity",self.reasons(dict(answer,packet_id="foreign")))
        self.assertIn("signal_reference",self.reasons(dict(answer,signal_ref=True)))
        self.assertIn("incomplete_file_coverage",self.reasons(dict(answer,files=answer["files"][:1])))

    def test_exact_reference_and_unsupported_quote(self):
        answer=self.fixture.answer(self.packet)
        answer["verdict"]="code_mechanism_indicated"
        answer["files"][0].update(status="code_mechanism_indicated",line_start=2,line_end=2,
                                   quote="func spin() { for {} }",reason="Unbounded active loop.")
        self.assertEqual(self.reasons(answer),["valid"])
        shifted=deepcopy(answer)
        shifted["files"][0].update(line_start=1,line_end=1)
        self.assertEqual(self.reasons(shifted),["quote_exact_mismatch","quote_unique_elsewhere"])
        whitespace=deepcopy(answer)
        whitespace["files"][0]["quote"]="  func spin() { for {} }"
        self.assertEqual(self.reasons(whitespace),["quote_exact_mismatch","quote_whitespace_only"])
        invented=deepcopy(answer)
        invented["files"][0]["quote"]="unobserved implementation"
        self.assertEqual(self.reasons(invented),["quote_exact_mismatch","quote_not_exact_in_file"])
        self.assertIn("verdict_file_inconsistency",
                      self.reasons(dict(answer,verdict="resource_pressure_more_supported")))

    def test_nonsemantic_failures_are_not_uncertainty(self):
        self.assertEqual(diagnose(self.packet,{"status":"api_rejected"}),["provider_failure"])
        self.assertEqual(diagnose(self.packet,{"status":"received","finish_reason":"length"}),["incomplete_response"])
        self.assertEqual(diagnose(self.packet,{"status":"received","finish_reason":"stop","text":"bad"}),["malformed_json"])


if __name__=="__main__":
    unittest.main()
