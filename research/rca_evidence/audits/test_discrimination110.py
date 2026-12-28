"""Positive and negative controls for the offline evidence comparison."""

from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

import discrimination110 as audit
import competition110 as cohort


def candidate(name, yes="B", no="", scope="same", ref=1):
    def proof(axis):
        return dict(
            verdict="supported" if axis in yes else "refuted" if axis in no else "unknown",
            positive=[ref] if axis in yes else [],
            negative=[ref] if axis in no else [],
            source_conflicts=[],
        )

    return dict(
        name=name,
        scope=(scope,),
        observed=True,
        counters=[],
        required=0,
        proof={k: proof(k) for k in "BMLX"},
    )


class Evidence(TestCase):
    def test_unknown_is_not_opposition(self):
        r = cohort.inventory([candidate("a", "BML"), candidate("b")])
        self.assertTrue(r["multiple_bound"])
        self.assertFalse(r["shared"] or r["split_M"] or r["split_L"])

    def test_scope_and_provenance(self):
        a = candidate("a", "BM")
        for b in [candidate("b", "BM", scope="other"), dict(candidate("b", "BM"), observed=False)]:
            self.assertFalse(cohort.relations([a, b]))

    def test_coexistence(self):
        r = cohort.inventory([candidate("a", "BML"), candidate("b", "BML")])
        self.assertTrue(r["shared"] and r["both_linked"])
        self.assertFalse(r["bounded"] or r["split_L"])

    def test_bounded_evidence_does_not_close_exclusion(self):
        a = dict(candidate("a", "BML"), counters=[("b", [1])])
        b = candidate("b@local", "BM")
        r = audit.coverage([a, b], lambda name: name == "a")
        self.assertTrue(r["correct_bounded"])
        self.assertFalse(r["correct_all"] or r["wrong_bounded"])

    def test_refutation_not_just_unknown(self):
        a = candidate("a", "BM")
        change = cohort.change([a, candidate("b")], [a, candidate("b", "B", "M", ref=-2)], -2)
        self.assertTrue(change["split"] and change["cited_M"])

    def test_reference_required(self):
        info = dict(
            candidate_source="observed",
            competition_scope_key=["local"],
            conditions=candidate("a", "BM", ref=7)["proof"],
        )
        ledger = NS(
            evaluated=[(NS(identity="a"), info)],
            entries=[dict(step=7, status="observed", error="failed")],
        )
        self.assertFalse(cohort.joint(cohort.evidence(ledger)))

    def test_added_correct_without_discrimination(self):
        a = candidate("a", "BM")
        result = audit.effects(
            [a, candidate("b")], [a, candidate("b", "BM", ref=-2)], -2, lambda n: n == "b"
        )
        self.assertTrue(result["shared"] and result["new_correct"] and result["cited_M"])
        self.assertFalse(result["split"] or result["new_correct_link"] or result["bounded"])

    def test_loss_and_wrong_gain(self):
        out = audit.effects([candidate("a", "BM")], [candidate("b", "BM")], -2, lambda n: n == "a")
        self.assertTrue(out["lost_correct"] and out["new_wrong"] and out["membership"])
        self.assertFalse(out["split"])

    def test_repeat_is_not_new_evidence(self):
        a = [candidate("a", "BM"), candidate("b", "B", "M")]
        self.assertFalse(any(cohort.change(a, a, -2).values()))

    def test_branch_isolation_and_future_cut(self):
        rows = [dict(step=i, tool="x", arguments={}, observation="", error=None) for i in [1, -1, 2, 3]]
        s = NS(case=("a", "1"), arms={"direct": NS(obs=rows)})
        p = dict(step=2, view=[], actions=[(k, [(None, "M", 2, "yes", "no")]) for k in ("x", "y")])
        seqs = []

        def replay(seq, *args):
            seqs.append([(r["step_id"], r["action_name"]) for r in seq])
            return []

        def read(action, reg, i):
            return dict(step_id=i, action_name=action, error=None)

        from contextlib import nullcontext

        with (
            patch.object(audit, "registry"),
            patch.object(audit, "replay", replay),
            patch.object(
                audit.fixture, "metadata_canary", lambda _: nullcontext({"label_read_attempts": 0})
            ),
            patch.object(audit, "run", read),
        ):
            audit.fork(s, "direct", p, None, None)
        first = seqs[0]
        self.assertEqual(first, [(1, "x"), (-1, "x"), (2, "x")])
        self.assertEqual(
            seqs[1:], [first + [(-2, a)] + tail for a in ("x", "y") for tail in [[], [(3, "x")]]]
        )

    def test_units(self):
        s = NS(trace=1, case=("a", "1"))
        t = NS(trace=2, case=s.case)
        r = audit.summarize([(x, dict(hit=True)) for x in [s, s, t]], ["hit"])
        self.assertEqual(r["hit"], dict(n=3, traces=2, cases=1))
