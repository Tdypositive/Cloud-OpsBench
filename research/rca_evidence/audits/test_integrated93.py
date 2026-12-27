"""Synthetic checks of v2 decisions and request boundaries."""

from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

import cdea_integrated as v2
import native_main_experiment as main
from controls92 import synthetic, C, S, T
from cdea_filters import packet
from test_evidence88 import REG, append, empty, coverage, owned


def local(bits, event=None, **kw):
    ledger = synthetic(empty(), bits, event or bits, **kw)
    ledger.steps = ledger.steps[:2]
    ledger.entries = ledger.entries[:2]
    ledger.actions = []
    return ledger


class Integrated(unittest.TestCase):
    def test_frozen_policy_and_isolation(self):
        params = dict(
            cohort_digest="",
            model="fixture",
            temperature=0,
            qwen=False,
            settings={},
            seed=1,
            selected_arms=["native_cdea"],
            evidence_guidance=True,
        )
        for change in (
            dict(evidence_guidance=1),
            dict(gap_guidance=True),
            dict(quiet_placement=True),
            dict(stateful_cdea=True),
            dict(focused_cdea=True),
            dict(node_event_lines=True),
            dict(selected_arms=["native_baseline"]),
            dict(selected_arms=["native_asrs", "native_cdea"]),
        ):
            with self.assertRaises(ValueError):
                main.make_plan(None, [], **(params | change))
        self.assertEqual(main.frozen_cdea_policy(params, True), v2.POLICY)
        self.assertIsNone(main.frozen_cdea_policy(params, False))

    def test_single_does_not_invent_competitors(self):
        for bit, key in [(C, "cordon"), (S, "selector"), (T, "ordinary_taint")]:
            l = local([bit] * 4)
            rows, reason = v2.compare_filters(packet(l))
            self.assertFalse(any("minimal_relaxations" in r for r in v2.decide(l, REG)[0]))
            self.assertEqual(rows[0]["blocked"], {key: 4})
            self.assertNotIn("check", rows[0])

    def test_mixed_reuses_pod_without_owner_or_ranking(self):
        for first, passing in ((C, 1), (C | S, 0)):
            for reverse in (True, False):
                l = local([first, S, S, S], [C, S, S, S], reverse=reverse)
                rows, reason = v2.decide(l, REG)
                if first == C | S:
                    self.assertFalse(any("minimal_relaxations" in r for r in rows))
                    rows, reason = v2.compare_filters(packet(l))
                self.assertEqual(reason, "reuse")
                (row,) = rows
                self.assertEqual(row["scope"], "pod_only")
                self.assertEqual(row["passing_if_only_this_filter_is_relaxed"]["cordon"], passing)
                self.assertTrue({"root_cause", "rank", "check", "fault_object"}.isdisjoint(row))

    def test_conflict_or_tie(self):
        l = local([C, S, S, S])
        l.state["conflicts"] = [2]
        self.assertEqual(v2.decide(l, REG), ([], "conflict"))
        with patch.object(v2.gap, "frontier", return_value=([], "unresolved_tie")):
            self.assertEqual(v2.decide(l, REG), ([], "unresolved_tie"))

    def test_missing_evidence(self):
        for defect in ("unknown", "duplicate", "not_ready", "missing"):
            rows, _ = v2.decide(local([C, S, S, S], defect=defect), REG)
            self.assertFalse(any("minimal_relaxations" in row for row in rows))

    def test_rejection_not_inferred_from_healthy_pods(self):
        rows, reason = v2.decide(coverage(), REG)
        self.assertEqual(reason, "offer")
        self.assertEqual(rows[0]["refs"], [1, 2])
        self.assertEqual(rows[0]["goals"], ["coverage"])
        self.assertEqual(rows[0]["check"]["arguments"]["resource_type"], "deployments")
        self.assertFalse(v2.decide(coverage(alert=None), REG)[0])
        self.assertFalse(v2.decide(coverage(limit=1), REG)[0])

    def test_unobserved_and_wrong_scope(self):
        l = coverage()
        for args in [
            dict(namespace="z", resource_type="deployments"),
            dict(namespace="n", resource_type="deployment", name="unseen"),
        ]:
            tool = "DescribeResource" if "name" in args else "GetResources"
            wire = dict(tool=tool, arguments=args, basis=1, supports="positive", challenges="negative")
            self.assertFalse(v2.proposal(l, REG, ("test", wire))[0])

    def test_receipt_delivery_and_tamper(self):
        l = local([C, S, S, S])
        a = NS(ledger=l, records=[], registry=REG)
        self.assertEqual(v2.advance(a, []), "")
        self.assertTrue(v2.advance(a, l.steps))
        self.assertFalse(v2.advance(a, l.steps))
        a.records.clear()
        for key, value in (("observation", "changed"), ("action_input", {}), ("error", "failed")):
            h = deepcopy(l.steps)
            setattr(h[0], key, value)
            self.assertFalse(v2.advance(a, h))
            a.records.clear()

    def test_extra_read_not_repeated(self):
        l = coverage()
        l.actions = []
        a = NS(ledger=l, records=[], registry=REG)
        self.assertTrue(v2.advance(a, l.steps))
        append(
            l,
            "GetResources",
            "NAME READY STATUS RESTARTS AGE\ny 1/1 Running 0 1s",
            namespace="n",
            resource_type="pods",
        )
        self.assertFalse(v2.advance(a, l.steps))
        append(l, "GetResources", "", error="failed", namespace="n", resource_type="deployments")
        self.assertFalse(v2.advance(a, l.steps))

    def test_shared_owner(self):
        l = owned()
        rows, reason = v2.decide(l, REG)
        self.assertEqual(reason, "offer")
        self.assertEqual(rows[0]["goals"], ["shared_binding"])
