import unittest
from types import SimpleNamespace

from asrs_decision import Candidate, Finding
from cdea_link_context import link_context, restart


RAW = """Name: alpha-1
Namespace: test
Status: Running
Containers:
  worker:
    State: Running
      Started: Fri, 21 Nov 2025 12:05:00 +0000
    Last State: Terminated
      Started: Fri, 21 Nov 2025 12:01:00 +0000
      Finished: Fri, 21 Nov 2025 12:04:00 +0000
    Restart Count: 1
Conditions:
"""


class TestContext(unittest.TestCase):
    def test_same_pod_restart(self):
        event = restart(RAW, "test", "alpha-1")
        self.assertEqual(event["container"], "worker")
        self.assertEqual(event["count"], 1)

    def test_missing_ambiguous_or_contradictory_execution(self):
        for raw in (RAW.replace("12:04", "12:06"), RAW.replace("12:01", "12:05"),
                    RAW.replace("worker:", "worker:\n  another:"), RAW.replace("Count: 1", "Count: 0"),
                    RAW.replace("alpha-1", "alpha-12"), RAW.replace("test", "other"),
                    RAW.replace(" +0000", ""), RAW + RAW, None):
            self.assertIsNone(restart(raw, "test", "alpha-1"))

    def test_restart_does_not_grant_linkage_or_incident_trigger(self):
        support = Finding(frozenset({1}))
        c = Candidate("a", "snapshot", support, support, Finding(), Finding())
        info = dict(validator="snapshot_runtime", pod="alpha-1")
        e = dict(step=1, tool="DescribeResource", status="observed",
                 args=dict(resource_type="pod", name="alpha-1", namespace="test"))
        ledger = SimpleNamespace(namespace="test", entries=[e], evaluated=[(c, info)], raw=lambda _:RAW)
        context = link_context(ledger)
        self.assertIn(1, context["restarts"])
        self.assertEqual(context["findings"]["a"]["local_link"], [])
        self.assertEqual(context["incident_trigger"], "not_assessed")
        self.assertEqual(c.conditions["L"], "unknown")
        e["error"] = "incomplete"
        self.assertFalse(link_context(ledger)["findings"])
        self.assertFalse(link_context(ledger)["restarts"])

    def test_aggregate_uses_only_observed_source(self):
        blank = Finding()
        c = Candidate("p", "snapshot", blank, blank, blank, blank)
        info = dict(performance_context=dict(source_ref=4, rows=[{}], status="observed_aggregate"))
        entry = dict(step=4, tool="GetAlerts", status="observed")
        ledger = SimpleNamespace(entries=[entry], evaluated=[(c, info)])
        self.assertEqual(link_context(ledger)["aggregate_refs"], [4])
        self.assertFalse(link_context(ledger)["findings"])
        entry["status"] = "unknown"
        self.assertFalse(link_context(ledger)["aggregate_refs"])
