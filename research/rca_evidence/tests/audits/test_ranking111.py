"""Controls for rank attribution, invariance and retrospective coverage."""

from copy import deepcopy
from types import SimpleNamespace as NS
from unittest import TestCase

import ranking111 as audit
from test_discrimination110 import candidate
from test_priority105 import S, row, item


def wire(key, axis, priority=0, **kwargs):
    r = item(axis, priority, **kwargs)
    return dict(key=key, scope=S, priority=r["priority"], targets=[vars(t) for t in r["targets"]])


class Ranking(TestCase):
    def test_positive_control_different_preference(self):
        rows = [wire("x", "X", role="discriminator", rival="b"), wire("m", "M", 1, name="c")]
        state = [row("X"), row("M", "c")] + [row(k, n, "resolved") for n in ("a", "b") for k in "BM"]
        original = deepcopy((rows, state))
        r = audit.check_invariance(rows, state, True)
        self.assertEqual(r["tops"], [["m"], ["x"], ["m"]])
        self.assertTrue(audit.metrics(r, 2)["rank_pick"])
        self.assertEqual(original, (rows, state))

    def test_supplement_singleton_control(self):
        rows = [wire("a", "L"), wire("b", "M")]
        result = audit.check_invariance(rows, [row("L"), row("M")], False)
        self.assertEqual(result["tops"], [["a", "b"], ["b"], ["b"]])
        self.assertTrue(audit.metrics(result, 2)["dynamic_pick"])
        self.assertFalse(audit.metrics(result, 2)["rank_pick"])

    def test_three_equivalent_options_remain_tied(self):
        rows = [wire(k, "M") for k in "qaz"]
        result = audit.check_invariance(rows, [row("M")], False)
        self.assertEqual(result["tops"], [list("aqz")] * 3)
        self.assertFalse(audit.metrics(result, 3)["dynamic_pick"])

    def test_cross_scope_does_not_promote(self):
        rows = [wire("a", "L"), wire("b", "M")]
        rows[0]["targets"][0]["scope"] = ("other",)
        result = audit.check_invariance(rows, [dict(row("L"), scope=["other"]), row("M")], False)
        self.assertTrue(result["cross"])
        self.assertFalse(result["comparable"])
        self.assertFalse(audit.metrics(result, 2)["dynamic_pick"])

    def test_unverified_candidate_preserves_v3(self):
        rows = [wire("a", "M"), dict(wire("b", "B", 1), targets=[])]
        res = audit.check_invariance(rows, [row("M")], True)
        self.assertTrue(res["incomplete"])
        self.assertEqual(res["tops"], [["b"]] * 3)

    def test_tie_change_without_unique_action(self):
        r = dict(
            tops=[["a", "b"], ["a", "b"], ["a", "b", "c"]],
            incomplete=False,
            cross=False,
            comparable=True,
        )
        flags = audit.metrics(r, 3)
        self.assertTrue(flags["rank_set"])
        self.assertFalse(flags["rank_pick"])

    def test_single_action_is_not_a_ranking_opportunity(self):
        r = audit.check_invariance([wire("a", "M")], [row("M")], False)
        self.assertFalse(r["comparable"])
        self.assertEqual(r["tops"], [["a"]] * 3)

    def test_empty_does_not_create_an_action(self):
        self.assertEqual(audit.decisions([], [], True)["tops"], [[], [], []])

    def test_gap_requires_exact_scope_and_axis(self):
        proof = candidate("h", "BM")
        view = [proof]
        correct = lambda name: name == "h"
        ref = dict(end=audit.previous.coverage(view, correct), only_wrong=False, delayed=True)
        terminal = dict(
            view=view,
            details=[
                dict(
                    name="h",
                    scope=("same",),
                    axes=[],
                    checks=0,
                    limit=None,
                    partial=False,
                    residual=False,
                    displayed={},
                    unassigned=False,
                    joint=False,
                    template=False,
                )
            ],
        )
        targets = [("h", ("same",), "M"), ("h", ("other",), "L"), ("other", ("same",), "L")]
        ranks = [dict(targets=[("q", targets)], permit=True, stats={})]
        s = NS(terminal=terminal, ranks={"direct": ranks}, arms={"direct": NS(current={})})
        self.assertEqual(audit.gap_path(s, ref, correct)["positions"], 0)
        targets.append(("h", ("same",), "L"))
        ranks[0]["permit"] = False
        g = audit.gap_path(s, ref, correct)
        self.assertEqual((g["positions"], g["eligible"]), (1, 0))
        ranks[0]["permit"] = True
        self.assertEqual(audit.gap_path(s, ref, correct)["unique"], 1)

    def test_displayed_split_supports_two_relaxations(self):
        result = audit.displayed({1, 2, 3, 4}, {"a": [1, 2], "b": [3, 4], "c": []}, "a")
        self.assertTrue(result["partition"] and result["balanced_partition"])
        self.assertTrue(result["multiple_relaxations"] and result["own_witness"])
        self.assertFalse(result["full_displayed"])

    def test_uncovered_or_invalid_domain_cannot_prove_split(self):
        for blocks in [{"a": [1], "b": []}, {"a": [1, 2], "b": [3]}]:
            self.assertFalse(audit.displayed({1, 2}, blocks, "a"))

    def test_shared_node_is_not_a_partition(self):
        result = audit.displayed({1, 2, 3}, {"a": [1, 2], "b": [2, 3]}, "a")
        self.assertFalse(result["partition"] or result["balanced_partition"])
        self.assertTrue(result["multiple_relaxations"])
