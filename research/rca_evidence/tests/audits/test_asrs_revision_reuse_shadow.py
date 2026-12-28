import unittest
from types import SimpleNamespace
from copy import deepcopy
from asrs_revision_reuse_shadow import make_ticket,assess

class ShadowTest(unittest.TestCase):
    def setUp(self):
        self.ledger=SimpleNamespace(namespace="fixture",entries=[{"step":4,"tool":"GetSourceCode","observation_sha256":"2"*64}])
        self.event=dict(review_phase="deferred_semantic_candidate_revision",round=4,decision="continue",
             lead_candidate=dict(root_cause="old",fault_object="app/demo"))
        prior=dict(status="structurally_valid_code_assessment",comparative_verdict="code_more_supported",selected_cause="new",
                   model_calls=1,request_round=5,packet_id="c"*64,unknown_source_count=0,reviewed_source_count=2,
                   native_acceptance_authorized=False,code_indications=[dict(ref=4,line_start=1,line_end=2)],effect_ref=3)
        self.event.update(performance_semantic_shadow=prior,
                          semantic_redraft=dict(candidate="new@app/demo",packet_id=prior["packet_id"],effect_ref=3,
                              source_indications=prior["code_indications"],native_acceptance_authorized=False))
        self.review=dict(prior,model_calls=0,reused=True)
        self.gate=dict(proposed="new@app/demo",decision="abstain",terminal_status="stalled",acceptance_policy="observable_sufficient",
                       material_rivals=[],conflicting_candidates=[],next_action=None,
                       observable_competition=dict(positive_or_unassessed_read_rivals=[],pending_discriminative_reads=[]))
        self.qual=dict(candidate="new@app/demo",decision="eligible_for_experimental_review",reasons=[],
                       required_next_action="numbered_review")

    def outcome(self,fresh=True,consecutive=True,ledger=None,review=None,gate=None,qual=None):
        t=make_ticket(self.event,self.ledger)
        return assess(t,ledger or self.ledger,gate or self.gate,qual or self.qual,review or self.review,
                      draft_fresh=fresh,consecutive=consecutive)

    def test_exact_immutable_positive_is_eligible_in_shadow_only(self):
        r=self.outcome()
        self.assertTrue(r["shadow_eligible"])
        self.assertFalse(r["acceptance_authorized"])
        self.assertEqual(r["current_next_gate"],"numbered_review")

    def test_stale_fork_or_nonconsecutive_draft_rejected(self):
        self.assertFalse(self.outcome(fresh=False)["shadow_eligible"])
        self.assertFalse(self.outcome(consecutive=False)["shadow_eligible"])
        stale=deepcopy(self.ledger)
        stale.entries[0]["observation_sha256"]="0"*64
        self.assertFalse(self.outcome(ledger=stale)["shadow_eligible"])
        stale.namespace="foreign"
        self.assertFalse(self.outcome(ledger=stale)["shadow_eligible"])

    def test_changed_assessment_identity_or_provenance_rejected(self):
        for field,value in [("packet_id","0"*64),("request_round",6),("effect_ref",19),("model_calls",1),
                            ("reused",False),("selected_cause","old"),("native_acceptance_authorized",True)]:
            with self.subTest(field=field):
                self.assertFalse(self.outcome(review=dict(self.review,**{field:value}))["shadow_eligible"])

    def test_different_app_rival_or_unqualified_policy_rejected(self):
        self.assertFalse(self.outcome(gate=dict(self.gate,proposed="new@app/else"))["shadow_eligible"])
        self.assertFalse(self.outcome(gate=dict(self.gate,material_rivals=["alternate@app/demo"]))["shadow_eligible"])
        self.assertFalse(self.outcome(qual=dict(self.qual,reasons=["unverified"]))["shadow_eligible"])

    def test_incomplete_handoff_does_not_create_ticket(self):
        self.assertIsNone(make_ticket(dict(self.event,strict_followups=[{}]),self.ledger))
        self.assertIsNone(make_ticket(dict(self.event,decision="accept"),self.ledger))
        self.event["semantic_redraft"]=dict(self.event["semantic_redraft"],source_indications=[])
        self.assertIsNone(make_ticket(self.event,self.ledger))

if __name__=="__main__":
    unittest.main()
