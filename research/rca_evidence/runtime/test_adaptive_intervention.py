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
