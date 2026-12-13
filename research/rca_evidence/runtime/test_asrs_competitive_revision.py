import unittest
from dataclasses import replace
from asrs_decision import Finding
from asrs_performance import performance_conditions
from asrs_competitive_revision import choose_ready_alternative,revision_offer
from semantic_response_normalization import normalize_response
from test_performance_semantic_review import SemanticReviewTest

class CompetitiveRevisionTest(unittest.TestCase):
    def setUp(self):
        self.fixture=SemanticReviewTest()
        self.ledger,self.cpu,self.info=self.fixture.fixture()
        self.lead,self.lead_info=performance_conditions(self.ledger,
            {"root_cause":"pod_network_delay","fault_object":"app/app"},observable=True)
        self.evaluated=[(self.lead,self.lead_info),(self.cpu,self.info)]
        self.gate={"decision":"abstain","terminal_status":"stalled","acceptance_policy":"observable_sufficient",
                   "observable_competition":{"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
        self.plan={"selected":None}
    def choose(self,**kw):
        args=dict(ledger=self.ledger,evaluated=self.evaluated,proposed=self.lead.identity,
                  gate=self.gate,plan=self.plan,lead_review=None,remaining_models=3,used=set())
        return choose_ready_alternative(**(args|kw))
    def test_ready_alternative_is_only_redraft_offer(self):
        selected=self.choose()
        self.assertIsNotNone(selected)
        key,candidate,info,packet=selected
        self.assertEqual(candidate,self.cpu)
        review=normalize_response(packet,self.fixture.answer(packet))
        offer=revision_offer(self.ledger,selected,review,remaining_models=2)
        self.assertEqual(offer["candidate"],self.cpu.identity)
        self.assertFalse(offer["native_acceptance_authorized"])
        self.assertEqual(candidate.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(self.gate["decision"],"abstain")
        self.assertIsNone(self.choose(used={key}))
        self.assertIsNone(revision_offer(self.ledger,selected,review|{"packet_id":"stale"},remaining_models=2))
        self.assertIsNone(revision_offer(self.ledger,selected,review|{"comparative_verdict":"undetermined"},remaining_models=2))
        self.assertEqual(revision_offer(self.ledger,selected,review,remaining_models=0), offer)
    def test_obligations_budget_and_conflicts_are_not_bypassed(self):
        for changes in ({"material_rivals":["rival"]},{"conflicting_candidates":["rival"]},
                        {"blocked_by":"budget"},{"next_action":"read"},{"observable_competition":None},
                        {"observable_competition":{"positive_or_unassessed_read_rivals":["r"],"pending_discriminative_reads":[]}}):
            self.assertIsNone(self.choose(gate=self.gate|changes))
        self.assertIsNone(self.choose(plan={"selected":"read"}))
        self.assertEqual(self.choose(remaining_models=0), self.choose())
        self.assertIsNone(self.choose(lead_review={"packet_id":"reviewed","status":"structurally_valid_semantic_assessment"}))
        c=replace(self.lead,mechanism=Finding(source_conflicts=frozenset({1})))
        self.assertIsNone(self.choose(evaluated=[(c,self.lead_info),(self.cpu,self.info)]))
    def test_missing_foreign_or_ambiguous_comparators_not_reviewed(self):
        self.assertIsNone(self.choose(evaluated=self.evaluated[:1]))
        self.assertIsNone(self.choose(evaluated=self.evaluated+[self.evaluated[-1]]))
        ledger,cpu,info=self.fixture.fixture(full=False)
        lead,detail=performance_conditions(ledger,{"root_cause":"pod_network_delay","fault_object":"app/app"},observable=True)
        self.assertIsNone(self.choose(ledger=ledger,evaluated=[(lead,detail),(cpu,info)]))

if __name__=="__main__":
    unittest.main()
