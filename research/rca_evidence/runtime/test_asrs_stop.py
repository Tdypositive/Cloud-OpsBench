"""Pure controller tests, independent of model and tool execution."""
import unittest
from itertools import product
from asrs_stop import choose, Action


class StopTest(unittest.TestCase):
    def gate(self,decision="accept",terminal="resolved_bounded_local"):
        return {"decision":decision,"terminal_status":terminal,"reason":"bounded_local_discrimination"}

    def select(self,gate=None,**kwargs):
        return choose(gate or self.gate(),**(dict(remaining_tools=2,remaining_models=2,draft_fresh=True)|kwargs))

    def test_qualified_candidate_requires_validated_review(self):
        self.assertEqual(self.select().action,Action.REVIEW)
        self.assertEqual(self.select(review_state="matched",remaining_models=0).action,Action.ACCEPT)
        for state in ("rejected","invalid","changed"):
            self.assertEqual(self.select(review_state=state).action,Action.ABSTAIN)

    def test_stale_draft_requires_redraft_and_review_budget(self):
        for state,models in product(("pending","matched","rejected"),(0,1,2)):
            expected=Action.REDRAFT if models>=2 else Action.ABSTAIN
            self.assertEqual(self.select(draft_fresh=False,review_state=state,remaining_models=models).action,expected)

    def test_only_admitted_read_and_reserved_model_budget_can_continue(self):
        gate=self.gate("continue","need_more_evidence")
        for tools,models,available in product((0,1),(0,1,2),(True,False)):
            expected=Action.READ if tools and models>=2 and available else Action.ABSTAIN
            self.assertEqual(self.select(gate,remaining_tools=tools,remaining_models=models,read_available=available).action,expected)

    def test_candidate_repair_requires_qualification_budget_and_unused_version(self):
        gate=self.gate("abstain","stalled")
        for available,used,models in product((True,False),(True,False),(0,1,2)):
            expected=Action.REPAIR if available and not used and models>=2 else Action.ABSTAIN
            self.assertEqual(self.select(gate,alternative={"root_cause":"other"} if available else None,
                                         repair_used=used,remaining_models=models).action,expected)

    def test_provisional_is_not_formal_acceptance(self):
        gate=self.gate("abstain","provisionally_resolved")
        self.assertEqual(self.select(gate).action,Action.REVIEW)
        self.assertEqual(self.select(gate,review_state="matched").action,Action.PROVISIONAL)
        self.assertEqual(self.select(gate,review_state="rejected").action,Action.ABSTAIN)

    def test_unknown_or_invalid_inputs_fail_closed(self):
        for kwargs in ({"remaining_models":-1},{"remaining_tools":-1},{"review_state":"guess"}):
            with self.assertRaises(ValueError):
                self.select(**kwargs)
        with self.assertRaises(ValueError):
            self.select(self.gate("guess","unknown"))



    def test_observable_provisional_skips_review_but_not_native_accept_guard(self):
        gate=dict(self.gate("abstain","provisionally_resolved"),acceptance_policy="observable_sufficient")
        for budget in (0,1,2):
            result=self.select(gate,remaining_models=budget)
            self.assertEqual(result.action,Action.PROVISIONAL)
            self.assertEqual(result.models,0)
            self.assertEqual(result.reason,"unreviewed_provisional_not_native_accept")
        self.assertEqual(self.select(gate,review_state="rejected").action,Action.ABSTAIN)
        self.assertEqual(self.select(gate,draft_fresh=False).action,Action.REDRAFT)
        accept=dict(self.gate(),acceptance_policy="observable_sufficient")
        self.assertEqual(self.select(accept).action,Action.REVIEW)
        self.assertEqual(self.select(accept,remaining_models=0).action,Action.ABSTAIN)


if __name__=="__main__":
    unittest.main()
