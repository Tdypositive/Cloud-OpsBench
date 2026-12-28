"""Synthetic decision tests: no model calls and no benchmark labels."""
import unittest
from dataclasses import replace
from itertools import product

from asrs_decision import Candidate, Finding, Verdict, decide


YES = Finding(frozenset({"E1"}))
NO = Finding(negative=frozenset({"E2"}))
UNKNOWN = Finding()
CONFLICT = Finding(frozenset({"E1"}), frozenset({"E2"}))
BASE = Candidate("h1", "incident", YES, YES, YES, YES)


class DecisionTest(unittest.TestCase):
    def run_gate(self, candidates=(BASE,), **kwargs):
        options = dict(scope="incident", proposed="h1", format_valid=True,
                       remaining_tools=2, remaining_models=2)
        options.update(kwargs)
        return decide(candidates, **options)

    def test_four_valued_truth_table(self):
        for finding, expected in ((YES, Verdict.SUPPORTED), (NO, Verdict.REFUTED),
                                  (UNKNOWN, Verdict.UNKNOWN), (CONFLICT, Verdict.CONFLICT)):
            self.assertEqual(finding.verdict, expected)

    def test_all_256_condition_combinations(self):
        for findings in product((YES, NO, UNKNOWN, CONFLICT), repeat=4):
            with self.subTest(findings=findings):
                candidate = Candidate("h1", "incident", *findings)
                accepted = self.run_gate((candidate,))["decision"] == "accept"
                self.assertEqual(accepted, all(f == YES for f in findings))

    def test_bml_ablation_never_certifies_x(self):
        candidate = replace(BASE, exclusion=UNKNOWN)
        strict = self.run_gate((candidate,))
        local = self.run_gate((candidate,), acceptance_policy="bml_ablation")
        self.assertEqual(strict["decision"], "abstain")
        self.assertEqual(local["decision"], "accept")
        self.assertEqual(local["conditions"]["h1"]["X"], "unknown")
        self.assertEqual(local["qualification"], "local_attribution_not_exhaustive_exclusion")

    def test_bml_ablation_blocks_refutation_conflict_and_multiple_local_candidates(self):
        for exclusion in (NO, CONFLICT):
            result = self.run_gate((replace(BASE, exclusion=exclusion),), acceptance_policy="bml_ablation")
            self.assertEqual(result["decision"], "abstain")
        lead = replace(BASE, exclusion=UNKNOWN)
        rival = replace(BASE, identity="h2", exclusion=NO)
        self.assertEqual(self.run_gate((lead, rival), acceptance_policy="bml_ablation")["decision"], "abstain")
        conflict = replace(BASE, identity="h2", mechanism=CONFLICT)
        self.assertEqual(self.run_gate((lead, conflict), acceptance_policy="bml_ablation")["decision"], "abstain")
        self.assertEqual(self.run_gate((lead,), acceptance_policy="bml_ablation", proposed="h2")["decision"], "abstain")

    def test_bml_ablation_requires_all_three_local_conditions(self):
        for field in ("binding", "mechanism", "linkage"):
            for finding in (NO, UNKNOWN, CONFLICT):
                self.assertEqual(self.run_gate((replace(BASE, **{field: finding}),),
                                 acceptance_policy="bml_ablation")["decision"], "abstain")

    def test_cross_scope_cannot_qualify(self):
        result = self.run_gate((replace(BASE, scope="snapshot"),))
        self.assertEqual(result["reason"], "no_candidate_in_scope")
        self.assertEqual(result["decision"], "abstain")

    def test_unique_candidate_no_silent_rerank(self):
        self.assertEqual(self.run_gate(proposed="other")["reason"], "proposal_not_qualified_candidate")

    def test_invalid_format_never_accepts(self):
        self.assertEqual(self.run_gate(format_valid=False)["decision"], "abstain")

    def test_multiple_qualified_candidates_block(self):
        result = self.run_gate((BASE, replace(BASE, identity="h2")))
        self.assertEqual(result["reason"], "multiple_qualified_candidates")
        self.assertEqual(result["decision"], "abstain")

    def test_conflict_requires_validated_action(self):
        candidates = (replace(BASE, linkage=CONFLICT),)
        self.assertEqual(self.run_gate(candidates)["decision"], "abstain")
        self.assertEqual(self.run_gate(candidates, next_action="audit")["decision"], "continue")

    def test_budget_is_not_refutation(self):
        candidates = (replace(BASE, linkage=UNKNOWN),)
        for budget in ({"remaining_tools": 0}, {"remaining_models": 0, "next_action_model_cost": 1}):
            result = self.run_gate(candidates, next_action="audit", **budget)
            self.assertEqual(result["decision"], "continue")
            self.assertEqual(result["next_action"], "audit")
            self.assertNotIn("blocked_by", result)
            self.assertEqual(result["conditions"]["h1"]["L"], "unknown")

    def test_accept_at_zero_budget(self):
        self.assertEqual(self.run_gate(remaining_tools=0, remaining_models=0)["decision"], "accept")

    def test_duplicate_candidate_and_empty_scope_rejected(self):
        with self.assertRaises(ValueError):
            self.run_gate((BASE, BASE))
        with self.assertRaises(ValueError):
            self.run_gate(scope="")


if __name__ == "__main__":
    unittest.main()
