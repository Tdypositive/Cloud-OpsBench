import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
from adaptive_intervention import decide,run_ordinary_acquisition,record_semantic_use


def finding(v="unknown",p=(),n=()):
    return dict(verdict=v,positive=list(p),negative=list(n))


class InterventionTests(unittest.TestCase):
    def setUp(self):
        self.step=NS(step_id=3,action_type="tool",error=None)
        self.effect=dict(outcome="receipt_bound_key_verdict",
            attributed=[dict(candidate="h",condition="M",after="supported",refs=[3])],
            conflicts=[],lost=[],lost_local_contrasts=[])
        self.conditions=dict(B=finding("supported",[1]),M=finding("supported",[3]),
                             L=finding(),X=finding())
        self.ledger=NS(actions=[dict(ref=3,effect=self.effect)],
                       state={"Q":{"h":{"conditions":self.conditions}}})

    def test_fresh_current_native_key_progress_yields(self):
        d=decide(self.ledger,[self.step])
        self.assertEqual(d["mode"],"yield")
        self.assertEqual(d["witnesses"][0]["ref"],3)

    def test_gate_skips_entire_optional_chain(self):
        acq=Mock()
        self.assertIsNone(run_ordinary_acquisition(acq,[self.step],4,decide(self.ledger,[self.step])))
        self.assertEqual(acq.mock_calls,[])

    def test_next_turn_not_sticky(self):
        self.assertEqual(decide(self.ledger,[self.step])["mode"],"yield")
        later=NS(step_id=4,action_type="internal",error=None)
        d=decide(self.ledger,[self.step,later])
        self.assertEqual(d["mode"],"ordinary")
        acq=Mock()
        acq.advance.return_value=None
        acq.advance_reused_comparison.return_value=None
        acq.complete_resource_comparison.return_value=None
        acq.complete_effect_context.return_value=None
        run_ordinary_acquisition(acq,[later],4,d)
        acq.advance.assert_called_once_with(4)
        acq.complete_effect_context.assert_called_once_with(4)

    def test_unknown_or_coverage_not_positive_progress(self):
        for outcome in ("comparison_input_change","no_tracked_diagnostic_effect","unavailable","repeat"):
            self.effect["outcome"]=outcome
            self.assertEqual(decide(self.ledger,[self.step])["mode"],"ordinary")

    def test_stale_or_conflicted_finding_does_not_yield(self):
        self.conditions["M"]=finding()
        self.assertEqual(decide(self.ledger,[self.step])["mode"],"ordinary")
        self.conditions["M"]=finding("supported",[3])
        self.conditions["L"]=finding("conflict")
        self.assertEqual(decide(self.ledger,[self.step])["mode"],"ordinary")

    def test_mixed_progress_does_not_yield(self):
        self.effect["lost"]=[{}]
        self.assertEqual(decide(self.ledger,[self.step])["mode"],"ordinary")

    def test_automatic_or_wrong_receipt_not_native_progress(self):
        self.ledger.actions[-1]["ref"]=-1
        self.assertEqual(decide(self.ledger,[self.step])["mode"],"ordinary")

    def test_delayed_citation_is_not_causal_credit(self):
        self.ledger.actions.append(dict(ref=-1))
        frame=dict(step=4,proposals=[dict(citations=[dict(ref=3),dict(ref=-1),dict(ref=-1)])])
        use=record_semantic_use(frame,self.ledger,[dict(read=dict(receipt=dict(step=-1)))])
        self.assertEqual(use["cited_cdea_refs"],[-1])
        self.assertEqual(use["cited_native_refs"],[3])
        self.assertEqual(use["scope"],"citation_use_not_entailment_or_causal_benefit")


    def test_verified_yield_can_complete_only_the_named_endpoint_callback(self):
        class Acq:
            def continue_named_endpoint_on_yield(_,history,remaining,decision):
                return ("named_endpoint",history,remaining)
            def advance(_,remaining):
                raise AssertionError("Yield must not start ordinary reads")
        self.assertEqual(run_ordinary_acquisition(Acq(),[self.step],4,{"mode":"yield","tier":"verified"}),
                         ("named_endpoint",[self.step],4))

    def test_observation_yield_never_invokes_the_endpoint_callback(self):
        class Acq:
            def continue_named_endpoint_on_yield(_,history,remaining,decision):
                raise AssertionError("Only verified mechanism progress can open endpoint continuation")
        self.assertIsNone(run_ordinary_acquisition(Acq(),[self.step],4,{"mode":"yield","tier":"observation"}))


class LayeredTests(unittest.TestCase):
    def setUp(self):
        from adaptive_intervention import layered_decide
        self.decide=layered_decide
        self.step=NS(step_id=3,action_type="tool",error=None)
        self.effect=dict(outcome="comparison_input_change",attributed=[],conflicts=[],lost=[],lost_local_contrasts=[])
        self.conditions=dict(B=finding("supported",[1]),M=finding(),L=finding(),X=finding())
        self.ledger=NS(actions=[dict(ref=3,effect=self.effect,delta={"changed_goals":["comparison"]})],
            state={"Q":{"h":{"conditions":self.conditions}},
                   "V":{"h":{k:f["verdict"] for k,f in self.conditions.items()}}})
        self.p=dict(candidate="hash",condition="M",direction="supports",interpretation="tentative",
                    citations=[{"ref":1}],source_hashes=["hash1"])
        self.frame=dict(step=3,parsed=True,proposals=[self.p])
        edge={k:self.p[k] for k in ("condition","direction","interpretation","citations","source_hashes")}
        self.ledger.state["semantic"]={"H_proposed":{"hash":dict(canonical_status="mapped",
            canonical_identity="h",edges=[dict(edge,independent_candidate_check="unknown")])}}

    def test_observation_progress_and_nonconsecutive_courtesy(self):
        d=self.decide(self.ledger,[self.step])
        self.assertEqual((d["mode"],d["tier"]),("yield","observation"))
        self.assertEqual(self.decide(self.ledger,[self.step],previous_intervention=d)["mode"],"ordinary")
        self.ledger.actions[-1]["delta"]["changed_goals"]=[]
        self.assertEqual(self.decide(self.ledger,[self.step])["mode"],"ordinary")

    def test_current_object_binding_is_weak_progress(self):
        self.effect.update(outcome="receipt_bound_object_verdict",
                           attributed=[dict(candidate="h",condition="B",after="supported")])
        self.conditions["B"]=finding("supported",[3])
        self.assertEqual(self.decide(self.ledger,[self.step])["tier"],"observation")
        self.conditions["B"]=finding("supported",[1])
        self.assertEqual(self.decide(self.ledger,[self.step])["mode"],"ordinary")

    def test_novel_semantic_edge_not_verification(self):
        self.effect["outcome"]="no_tracked_diagnostic_effect"
        d=self.decide(self.ledger,[self.step],frame=self.frame)
        self.assertEqual(d["mode"],"ordinary")
        from adaptive_intervention import semantic_progress
        self.assertEqual(semantic_progress(self.ledger,self.frame,[])[0]["semantic_entailment"],"unverified")
        self.assertEqual(self.ledger.state["V"]["h"]["M"],"unknown")

    def test_paraphrase_and_repeat_not_new_progress(self):
        self.effect["outcome"]="no_tracked_diagnostic_effect"
        prior=[dict(proposals=[dict(self.p,interpretation="earlier wording")])]
        self.assertEqual(self.decide(self.ledger,[self.step],frame=self.frame,previous_frames=prior)["mode"],"ordinary")

    def test_inactive_or_conflicting_semantic_edge_not_progress(self):
        self.effect["outcome"]="no_tracked_diagnostic_effect"
        h=self.ledger.state["semantic"]["H_proposed"]["hash"]
        edge=h["edges"][0]
        h["edges"].append(dict(edge,direction="refutes"))
        self.assertEqual(self.decide(self.ledger,[self.step],frame=self.frame)["mode"],"ordinary")
        h["edges"]=[]
        self.assertEqual(self.decide(self.ledger,[self.step],frame=self.frame)["mode"],"ordinary")

    def test_conflict_and_repeat_override_weak_progress(self):
        self.ledger.state["conflicts"]=[1,3]
        self.assertEqual(self.decide(self.ledger,[self.step],frame=self.frame)["mode"],"ordinary")
        self.ledger.state["conflicts"]=[]
        self.effect["outcome"]="repeat"
        self.assertEqual(self.decide(self.ledger,[self.step],frame=self.frame)["mode"],"ordinary")

    def test_verified_yield_unchanged(self):
        self.effect.update(outcome="receipt_bound_key_verdict",
                           attributed=[dict(candidate="h",condition="M",after="supported")])
        self.conditions["M"]=finding("supported",[3])
        self.assertEqual(self.decide(self.ledger,[self.step],previous_intervention={"mode":"yield"})["tier"],"verified")
