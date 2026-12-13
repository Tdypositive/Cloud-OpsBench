"""Local comparisons change evidence presentation only."""
import unittest
from dataclasses import replace
from types import SimpleNamespace

from cdea_candidate_sets import comparison_update
from cdea_actions import Check
from native_cdea_acquisition import defer_unrelated_discovery


def finding(ref=None):
    return dict(verdict="supported" if ref else "unknown", positive=[ref] if ref else [],
                negative=[], source_conflicts=[])


class LocalFocus(unittest.TestCase):
    def setUp(self):
        self.a = dict(B=finding(1), M=finding(-1), L=finding(), X=finding())
        self.b = dict(B=finding(2), M=finding(), L=finding(), X=finding())
        self.group = dict(kind="bound_local", scope=["observed"],
                          members=[dict(candidate="h1", conditions=self.a),
                                   dict(candidate="h2", conditions=self.b)])
        self.pop = dict(sets=[self.group])
        self.change = dict(candidate="h1", condition="M", before="unknown", after="supported")
        self.effect = dict(outcome="receipt_bound_key_verdict", attributed=[self.change], conflicts=[])
        self.action = dict(ref=-1, effect=self.effect)

    def result(self):
        return comparison_update(self.pop, [self.action], [], {1, 2, -1}) or {}

    def test_unknown_does_not_refute(self):
        result = self.result()
        rows = result["local_evidence_focus"]["view"]["evidence"]
        self.assertEqual({r["M"] for r in rows}, {"supported","unknown"})
        self.assertNotIn("relative_comparison_advice", result)
        self.assertNotIn("consider_ahead", str(result))

    def test_joint_support(self):
        self.b["M"] = finding(2)
        self.assertEqual(self.result()["local_evidence_focus"]["view"]["focus"], "compare_effect_links")

    def test_binding_can_open_comparison(self):
        self.action["ref"] = 2
        self.change.update(candidate="h2", condition="B")
        self.assertIn("local_evidence_focus", self.result())
        self.a["M"] = finding()
        self.assertNotIn("local_evidence_focus", self.result())

    def test_unavailable_or_superseded(self):
        for status in ("repeat","unavailable"):
            self.effect["outcome"] = status
            self.assertNotIn("local_evidence_focus", self.result())
        self.effect["outcome"] = "receipt_bound_key_verdict"
        self.a["M"] = finding(1)
        self.assertNotIn("local_evidence_focus", self.result())

    def test_unbound_and_conflict(self):
        self.b["B"] = finding(99)
        self.assertNotIn("local_evidence_focus", self.result())
        self.b["B"] = finding(2)
        self.b["L"]["source_conflicts"] = [2]
        self.assertNotIn("local_evidence_focus", self.result())

    def test_no_aggregate_or_unscoped_hint(self):
        self.group["kind"] = "aggregate_context"
        self.assertNotIn("local_evidence_focus", self.result())
        self.group.update(kind="bound_local", scope=[])
        self.assertNotIn("local_evidence_focus", self.result())

    def test_link_contrast_still_uses_strong_gate(self):
        self.a["L"] = finding(-1)
        self.b["L"].update(verdict="refuted", negative=[-1])
        self.change["condition"] = "L"
        self.effect["new_local_contrasts"] = [dict(condition="L", current_ref_bound=True,
            positive_refs=[-1], negative_refs=[-1], supported="h1", refuted="h2")]
        result = self.result()
        self.assertEqual(result["relative_comparison_advice"]["consider_ahead"], "h1")
        self.assertNotIn("local_evidence_focus", result)

    def test_only_defer_stale_optional_search(self):
        check = Check("service_workload_discovery", "DescribeResource",
                      dict(resource_type="deployments", name="worker"), evidence_refs=(1,))
        self.group["scope"] = ["captured_local_route_configuration","ns","app/other","pod","rs"]
        ledger = SimpleNamespace(namespace="ns", state=dict(candidate_sets=self.pop), raw=lambda ref:"unrelated",
            entries=[dict(step=1, tool="DescribeResource", args=dict(resource_type="svc", name="worker")),
                     dict(step=2, status="observed", tool="GetResources", args={})])
        def defer(c):
            return defer_unrelated_discovery(("q",[c],[1]), ledger)
        self.assertTrue(defer(check))
        self.assertFalse(defer(replace(check, condition_groups=(("test",),))))
        self.assertFalse(defer(replace(check, evidence_refs=(2,))))
        self.assertFalse(defer(replace(check, role="validator_read")))
        ledger.entries[-1]["args"] = dict(resource_type="pods",namespace="ns")
        ledger.raw = lambda ref:"NAME READY LABELS\np 1/1 note=worker"
        self.assertTrue(defer(check))
        ledger.entries[-1]["args"]["resource_type"] = "deployment"
        ledger.raw = lambda ref:"NAME READY AGE\nworker 1/1 3m"
        self.assertFalse(defer(check))
        ledger.raw = lambda ref:"NAME READY AGE\nother 1/1 worker"
        self.assertTrue(defer(check))
        ledger.raw = lambda ref:"unrelated"
        ledger.entries.reverse()
        self.assertTrue(defer(check))
        self.group["scope"][2] = "app/worker"
        self.assertFalse(defer(check))
        self.group["scope"][2] = "app/other"
        ledger.entries[0].update(tool="GetAlerts")
        ledger.raw = lambda ref:"worker failed"
        self.assertFalse(defer(check))
        ledger.raw = lambda ref:"unrelated"
        self.pop["sets"].clear()
        self.assertFalse(defer(check))
