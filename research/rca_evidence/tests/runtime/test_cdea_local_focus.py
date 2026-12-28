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

    def test_log_roles_separate_records_and_metadata(self):
        import json
        from cdea_log_roles import log_roles
        def roles(*samples):
            raw = json.dumps({"patterns":[{"sample":json.dumps(s)} for s in samples]})
            return log_roles(raw,"worker","ns")
        self.assertEqual(roles({"error":"lookup worker on dns: no such host"}),["lookup_target"])
        self.assertEqual(roles({"error":"UnableToConnect on worker:8080"}),["connection_target"])
        self.assertEqual(roles({"message":"failed to connect to worker.ns.svc.cluster.local:80"}),["connection_target"])
        self.assertEqual(roles({"message":"failed to connect to worker.other.svc:443"}),[])
        self.assertEqual(roles({"error":"failed to connect to worker-old:443"}),[])
        self.assertEqual(roles({"namespace":"other","error":"failed to connect to worker"}),[])
        self.assertEqual(roles({"error":"failure","http.req.path":"/worker"}),[])
        self.assertEqual(roles({"error":"failed to connect to"}, {"message":"worker"}),["text_only"])
        self.assertEqual(roles({"error":"lookup worker"}, {"message":"cannot connect to worker"}),
                         ["connection_target","lookup_target"])

    def test_optional_log_mention_does_not_bind_workload(self):
        self.group["scope"] = ["captured_local_route_configuration","ns","app/other","pod","rs"]
        check = Check("service_workload_discovery", "DescribeResource",
                      dict(resource_type="deployments", name="worker"), evidence_refs=(1,))
        entry = dict(step=2, status="observed", tool="GetErrorLogs",
                     args=dict(service_name="source",namespace="ns"))
        ledger = SimpleNamespace(namespace="ns", state=dict(candidate_sets=self.pop),
            entries=[dict(step=1, tool="DescribeResource", args=dict(resource_type="svc", name="worker")), entry])
        def check_log(raw, deferred):
            ledger.raw = lambda ref:raw
            audit = {}
            self.assertEqual(defer_unrelated_discovery(("q",[check],[1]),ledger,audit), deferred)
            return audit
        check_log("see worker in dashboard",True)
        check_log("dial tcp: lookup worker on dns: no such host",True)
        check_log("worker",True)
        report = check_log("could not connect to worker:80",False)
        self.assertEqual(report["discovery_log_roles"][0]["ref"],2)
        entry["args"]["namespace"]="other"
        check_log("could not connect to worker:80",True)
        entry["args"].update(namespace="ns",service_name="worker")
        check_log("local failure",False)
        entry["error"]=True
        check_log("could not connect to worker:80",True)
