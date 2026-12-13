import unittest
from copy import deepcopy

from asrs_semantic_stop import packet_qualification, assess_semantic_stop
from performance_semantic_review import prepare_packet
from semantic_response_normalization import normalize_response
from semantic_comparison_ablation import project
import test_performance_semantic_review


class SemanticStopTest(unittest.TestCase):
    def setUp(self):
        f=test_performance_semantic_review.SemanticReviewTest()
        self.ledger,self.c,self.info=f.fixture()
        self.packet=prepare_packet(self.ledger,self.c,self.info)["packet"]
        self.review=normalize_response(self.packet,f.answer(self.packet))
        self.gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
                   "observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]},
                   "material_rivals":[],"conflicting_candidates":[],"next_action":None}
        self.plan={"selected":None}

    def assess(self,gate=None,review=None,plan=None,**kwargs):
        args={"draft_fresh":True,"remaining_models":1}|kwargs
        return assess_semantic_stop(self.ledger,self.c,self.info,gate or self.gate,
            plan or self.plan,review or self.review,**args)

    def test_qualified_shadow_does_not_accept_or_promote_causal_conditions(self):
        result=self.assess()
        self.assertEqual(result["decision"],"eligible_for_experimental_review")
        self.assertEqual(result["required_next_action"],"numbered_review")
        self.assertFalse(result["native_acceptance_authorized"])
        self.assertEqual(result["causal_conditions"],dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(self.gate["decision"],"abstain")
        self.assertEqual(self.assess(draft_fresh=False,remaining_models=2)["required_next_action"],
                         "redraft_then_numbered_review")
        self.assertEqual(self.assess(draft_fresh=False, remaining_models=0), self.assess(draft_fresh=False, remaining_models=2))

    def test_blockers_and_missing_review(self):
        for changes in ({"conflicting_candidates":["other"]},{"material_rivals":["other"]},
                        {"observable_competition":None},
                        {"observable_competition":{"positive_or_unassessed_read_rivals":[],
                                                   "pending_discriminative_reads":["other"]}},
                        {"blocked_by":"budget"},{"acceptance_policy":"graded_bounded"}):
            self.assertEqual(self.assess(gate=self.gate|changes)["decision"],"retain_native_abstention")
        self.assertEqual(self.assess(plan={"selected":"read"})["decision"],"retain_native_abstention")
        for changes in ({"packet_id":"stale"},{"comparative_verdict":"undetermined"},
                        {"status":"semantic_review_invalid_response"},{"unknown_source_count":1},
                        {"code_indication_refs":[1]},{"reviewed_source_count":1},
                        {"local_source_evidence":{"unreviewed_source_count":1}},
                        {"native_acceptance_authorized":True}):
            self.assertFalse(packet_qualification(self.packet,self.review|changes)["qualified"])

    def test_no_code_projection_not_eligible(self):
        p=project(self.packet,"signal_only")
        f=test_performance_semantic_review.SemanticReviewTest()
        review=normalize_response(p,f.answer(p))
        self.assertFalse(packet_qualification(p,review)["qualified"])


if __name__=="__main__":
    unittest.main()
