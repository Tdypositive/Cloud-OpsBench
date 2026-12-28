"""Synthetic controls for the proposed decisions, not accuracy measurements."""
from dataclasses import replace
from itertools import product
import unittest

from asrs_decision import Candidate, Finding, decide
from decision_boundary95 import Context, Competition, actionable_gaps, submission

Y = Finding(positive=frozenset({1}))
N = Finding(negative=frozenset({2}))
U = Finding()
C = Finding(positive=Y.positive, negative=N.negative)
BASE = Context(Candidate("h", "scope", Y, Y, U, U),
               Competition.NO_MATERIAL_RIVAL, frozenset({3}), True)


class BoundaryTest(unittest.TestCase):
    def test_four_values_across_all_conditions(self):
        for b, m, l, x in product((Y, N, U, C), repeat=4):
            lead = Candidate("h", "scope", b, m, l, x)
            gate = decide([lead], scope="scope", proposed="h", format_valid=True)
            outcome = submission(replace(BASE, lead=lead))
            self.assertEqual(outcome == "strict", gate["decision"] == "accept")
            if outcome in {"strict", "local", "limited"}:
                self.assertEqual((b, m), (Y, Y))
                self.assertIn(l, (Y, U))
                self.assertIn(x, (Y, U))
                self.assertEqual(outcome == "limited", l == U)
                self.assertEqual(outcome == "local", l == Y and x == U)

    def test_path_and_audited_exhaustion_required(self):
        self.assertEqual(submission(BASE), "limited")
        self.assertEqual(submission(replace(BASE, path_refs=frozenset())), "unresolved")
        self.assertEqual(submission(replace(BASE, remaining_evidence_unreachable=False)), "unresolved")
        self.assertEqual(submission(replace(BASE, material_conflict=True)), "unresolved")
        self.assertEqual(BASE.lead.conditions["L"], "unknown")
        self.assertEqual(BASE.lead.conditions["X"], "unknown")

    def test_competition_requires_observed_rival(self):
        check = replace(BASE, checks=frozenset({"X"}))
        self.assertFalse(actionable_gaps(check))
        rival = replace(check, competition=Competition.OPEN)
        self.assertEqual(actionable_gaps(rival), {"X"})
        self.assertEqual(submission(rival), "investigate")
        for state in (Competition.OPEN, Competition.UNASSESSED):
            ctx = replace(BASE, competition=state)
            self.assertFalse(actionable_gaps(ctx))
            self.assertEqual(submission(ctx), "unresolved")

    def test_missing_link_or_binding_can_motivate_check(self):
        for key in ("linkage", "binding", "mechanism"):
            lead = replace(BASE.lead, **{key: U})
            ctx = replace(BASE, lead=lead, checks=frozenset({key[0].upper()}),
                          remaining_evidence_unreachable=False)
            self.assertTrue(actionable_gaps(ctx))
            self.assertEqual(submission(ctx), "investigate")

    def test_conflict_needs_an_independent_check(self):
        conflict = replace(BASE, material_conflict=True, checks=frozenset({"conflict"}))
        self.assertEqual(submission(conflict), "investigate")
        self.assertEqual(submission(replace(conflict, checks=frozenset())), "unresolved")
        for invalid in (0, -1, True):
            ctx = replace(BASE, path_refs=frozenset({invalid}))
            self.assertEqual(submission(ctx), "unresolved")

    def test_local_is_not_strict(self):
        self.assertEqual(submission(replace(BASE, lead=replace(BASE.lead, linkage=Y))), "local")
        refuted = replace(BASE, lead=replace(BASE.lead, mechanism=N))
        self.assertEqual(submission(refuted), "revise")
