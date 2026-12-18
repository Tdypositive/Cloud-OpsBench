import json
from types import SimpleNamespace
import unittest
from cdea_entry_logs import entry_batch


class EntryProbeTest(unittest.TestCase):
    def setUp(self):
        self.ledger = SimpleNamespace(namespace="ns", entries=[], steps=[])
        self.alert = dict(type="Service",name="edge",status="ABNORMAL",
                          time_range="2026-01-01 01:00:00 ~ 2026-01-01 02:00:00",
                          evidence=["LATENCY_DEGRADATION [Slow Response] | x"])
        self.graph = ("[Service]: edge (Entrypoint)\n[Upstream (Called By)]: (User Traffic)\n"
                      "[Downstream (Calls)]:\nedge\n└── peer")

    def add(self, tool, raw, **args):
        self.ledger.entries.append(dict(step=len(self.ledger.entries)+1, tool=tool,
                                        args=args, status="observed"))
        self.ledger.steps.append(SimpleNamespace(observation=raw))

    def alerts(self):
        self.add("GetAlerts",json.dumps(dict(status="has_anomalies",alert_count=1,alerts=[self.alert])))

    def graph_read(self):
        self.add("GetServiceDependencies",self.graph,service_name="edge")

    def test_same_scope_two_refs(self):
        self.graph_read()
        self.assertIsNone(entry_batch(self.ledger))
        self.alerts()
        batch = entry_batch(self.ledger)
        self.assertEqual(batch[-1],{1,2})
        self.assertEqual(batch[1][0][0]["arguments"],dict(namespace="ns",service_name="edge"))

    def test_conflict(self):
        self.alerts()
        self.graph_read()
        self.graph = self.graph.replace("peer","other")
        self.graph_read()
        self.assertIsNone(entry_batch(self.ledger))

    def test_no_retry(self):
        self.alerts()
        self.graph_read()
        self.add("GetErrorLogs","",namespace="ns",service_name="edge")
        self.ledger.entries[-1]["status"]="failed"
        self.assertIsNone(entry_batch(self.ledger))

    def test_unrelated_alert(self):
        self.alert["name"]="peer"
        self.alerts()
        self.graph_read()
        self.assertIsNone(entry_batch(self.ledger))

    def test_rate_only(self):
        self.alert["evidence"]=["THROUGHPUT_DROP [RPS] | x"]
        self.alerts()
        self.graph_read()
        self.assertIsNone(entry_batch(self.ledger))
