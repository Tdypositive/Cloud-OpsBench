import json
import unittest
from types import SimpleNamespace

from asrs_performance import alert_rows, performance_conditions, performance_proposals


class PerformanceTest(unittest.TestCase):
    def sample(self):
        return {"status": "has_anomalies", "alert_count": 2, "alerts": [
            {"type": "Service", "name": "app", "time_range": "2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
             "status": "ABNORMAL", "evidence": ["RESOURCE_SATURATION [cpu_cfs] | Val: 0.824s (Throttled)",
                                               "LATENCY_DEGRADATION [Slow Response] | increased",
                                               "TRAFFIC_ANOMALY [Network Drop] | decreased"]},
            {"type": "Node", "name": "worker-01", "time_range": "2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
             "status": "ABNORMAL", "evidence": ["NETWORK_QUALITY_DEGRADED [TCP Retransmission] | increased"]}]}

    def ledger(self, *records):
        return SimpleNamespace(entries=[{"step": i, "tool": "GetAlerts", "args": {}, "status": "observed"}
                                       for i in range(1, len(records)+1)],
                               steps=[SimpleNamespace(observation=json.dumps(r)) for r in records])

    def test_categories_are_not_causal_evidence(self):
        ledger = self.ledger(self.sample())
        proposals = performance_proposals(ledger)
        self.assertEqual(len(proposals), 4)
        for proposal in proposals:
            candidate, info = performance_conditions(ledger, proposal)
            self.assertTrue(all(v == "unknown" for v in candidate.conditions.values()))
            row = info["performance_context"]["rows"][0]
            self.assertEqual(row["target"], proposal["fault_object"])
            self.assertEqual(row["timezone"], "unspecified")
            self.assertNotIn("packet_loss_rate", row["categories"])

    def test_invalid_alert_counts_and_windows(self):
        sample = self.sample()
        self.assertIsNone(alert_rows("{}"))
        self.assertIsNone(alert_rows(json.dumps(sample | {"alert_count": 1})))
        sample["alerts"][0]["time_range"] = "2025-12-26 00:01:00 ~ 2025-12-25 23:59:00"
        self.assertIsNone(alert_rows(json.dumps(sample)))

    def test_conflicting_aggregate_readings(self):
        other = self.sample()
        other["alerts"][0]["evidence"] = ["THROUGHPUT_DROP [RPS] | dropped"]
        candidate, _ = performance_conditions(self.ledger(self.sample(), other),
            {"root_cause": "pod_cpu_overload", "fault_object": "app/app"})
        self.assertEqual(candidate.binding.verdict, "conflict")
        self.assertEqual(candidate.binding.source_conflicts, {1, 2})


if __name__ == "__main__":
    unittest.main()
