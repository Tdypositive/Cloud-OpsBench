import json
import unittest

from cdea_latency_contrast import app_node_context
from cdea_online_state import OnlineLedger, alert_facts
from cdea_diagnostic_goals import network_questions
from test_asrs_code_defect import add
from test_cdea_diagnostic_goals import signal

LINE = "LATENCY_DEGRADATION [Slow Response] | demo-p95latency: Normal=3.01ms -> Current=6.02ms (+100%)"
NODE = signal("Node", "worker", ["NETWORK_QUALITY_DEGRADED [TCP Retransmission] | Normal=0retrans -> Current=4retrans (New Spike)"])


def add_alerts(ledger, *rows):
    add(ledger,"GetAlerts",{},json.dumps(dict(status="has_anomalies",alert_count=len(rows),alerts=rows)))


class LatencyComparisonTests(unittest.TestCase):
    def setUp(self):
        self.ledger = OnlineLedger("demo")
        self.app = signal("Service", "demo", [LINE])

    def test_typed_competing_signals_same_envelope_without_causal_promotion(self):
        add_alerts(self.ledger, self.app, NODE)
        q, = network_questions(self.ledger)
        facts, conflicts = alert_facts(self.ledger)
        self.assertFalse(conflicts)
        result = app_node_context(q, facts, {1})
        latency, = result["service_latency_not_network_rtt"]
        self.assertEqual(latency, dict(target="app/demo", quantile="p95", normal="3.01",
                                       current="6.02", unit="ms", ref=1))
        self.assertEqual(result["node_retransmission_not_loss_rate"][0]["target"], "node/worker")
        self.assertIsNone(app_node_context(q, facts, {2}))
        self.assertIsNone(app_node_context(dict(q, window="elsewhere"), facts, {1}))
        self.assertTrue(all(v["M"] == v["L"] == "unknown" for v in self.ledger.state["V"].values()))
        add_alerts(self.ledger, self.app)
        self.assertFalse(alert_facts(self.ledger)[0])

    def test_invalid_or_duplicate_evidence_keeps_only_raw_context(self):
        for invalid in [LINE.replace("demo-", "different-"), LINE.replace("6.02ms","6.02s"),
                        LINE.replace("p95","p950"), LINE.replace("6.02","1.02"),
                        LINE+" | "+LINE.split(" | ")[1], LINE+" garbage", LINE.replace("3.01","0")]:
            ledger = OnlineLedger("demo")
            add_alerts(ledger, signal("Service", "demo", [invalid]), NODE)
            self.assertNotIn("service_latency", alert_facts(ledger)[0][0])
        add_alerts(self.ledger, self.app, NODE, self.app)
        self.assertFalse(any("service_latency" in f for f in alert_facts(self.ledger)[0]))

    def test_separate_quantiles_not_merged(self):
        other = LINE.split(" | ")[1].replace("p95", "p99").replace("6.02", "9.03").replace("+100%", "+200%")
        add_alerts(self.ledger, signal("Service", "demo", [LINE+" | "+other]), NODE)
        data = alert_facts(self.ledger)[0][0]["service_latency"]
        self.assertEqual([(x["quantile"], x["current"]) for x in data], [("p95","6.02"),("p99","9.03")])
