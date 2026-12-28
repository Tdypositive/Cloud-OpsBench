import unittest
from copy import deepcopy
from semantic_partial_audit import inspect_partial
import test_performance_semantic_review


class PartialAuditTest(unittest.TestCase):
    def setUp(self):
        fixture=test_performance_semantic_review.SemanticReviewTest()
        self.packet=fixture.packet()
        self.answer=fixture.answer(self.packet)
        self.answer["files"][0].update(status="code_mechanism_indicated",line_start=1,line_end=1,
                                       quote="func spin() { for {} }")
        self.answer["files"]=self.answer["files"][:1]

    def test_local_indication_does_not_complete_missing_files(self):
        report=inspect_partial(self.packet,self.answer)
        self.assertEqual(report["unreviewed_source_count"],1)
        self.assertEqual(report["code_indications"],[{"ref":self.packet["sources"][0]["ref"],
                                                     "line_start":2,"line_end":2}])
        self.assertTrue(report["resource_claim_conflicts_with_local_indication"])
        self.assertFalse(report["native_acceptance_authorized"])
        self.assertNotIn("comparative_verdict",report)

    def test_missing_foreign_duplicate_and_unobserved_code(self):
        for kind in ("foreign_packet","foreign_signal","duplicate","invented","foreign_ref"):
            answer=deepcopy(self.answer)
            if kind=="foreign_packet":
                answer["packet_id"]="wrong"
            elif kind=="foreign_signal":
                answer["signal_ref"]=True
            elif kind=="duplicate":
                answer["files"].append(deepcopy(answer["files"][0]))
            elif kind=="invented":
                answer["files"][0]["quote"]="not observed"
            else:
                answer["files"][0]["ref"]=999
            result=inspect_partial(self.packet,answer)
            self.assertFalse(result and result["code_indications"])


if __name__=="__main__":
    unittest.main()
