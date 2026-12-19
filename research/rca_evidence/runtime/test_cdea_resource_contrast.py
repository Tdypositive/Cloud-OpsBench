import json
import unittest
from types import SimpleNamespace
from asrs_decision import Candidate, Finding
from cdea_resource_contrast import resource_contrasts


class ContrastTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(type="Service", name="shop", status="ABNORMAL",
                        time_range="2026-02-01 02:00:00 ~ 2026-02-01 02:01:00",
                        evidence=["RESOURCE_SATURATION [cpu_cfs] | Val=2s throttled",
                                  "RESOURCE_SATURATION [cpu] | Normal=1 cores -> Current=2 cores (+100%)"])
        self.bound = Finding(frozenset({1,2}))
        self.ledger = SimpleNamespace(
            entries=[dict(step=1,status="observed",tool="GetAlerts",args={}),
                     dict(step=2,status="observed",tool="GetAppYAML",args={"app_name":"shop"})],
            evaluated=[(Candidate(cause+"@app/shop","snapshot",self.bound,Finding(),Finding(),Finding()),
                        {"validator":"snapshot_performance_context"})
                       for cause in ("pod_cpu_overload","pod_network_delay")])

    def observe(self, *rows):
        raw = json.dumps(dict(status="has_anomalies",alert_count=len(rows),alerts=rows))
        self.ledger.steps = [SimpleNamespace(observation=raw), SimpleNamespace(observation="manifest")]
        return resource_contrasts(self.ledger)

    def test_indication_does_not_establish_linkage(self):
        result, = self.observe(self.row)
        self.assertEqual(result["binding_refs"],[2])
        self.assertEqual(result["latency_context"],"unverified")
        for c,_ in self.ledger.evaluated:
            self.assertEqual(c.conditions["M"],"unknown")

    def test_different_scope(self):
        self.assertEqual(self.observe(dict(self.row,name="peer")),[])

    def test_no_combining_alert_rows(self):
        self.assertEqual(self.observe(self.row,self.row),[])

    def test_no_binding(self):
        self.ledger.entries[1]["error"]="missing"
        self.assertEqual(self.observe(self.row),[])

    def test_no_peer(self):
        self.ledger.evaluated.pop()
        self.assertEqual(self.observe(self.row),[])

    def test_throttling_alone(self):
        self.row["evidence"].pop()
        self.assertEqual(self.observe(self.row),[])

    def test_no_reopening_refuted_peer(self):
        candidate, info = self.ledger.evaluated.pop()
        self.ledger.evaluated.append((Candidate(candidate.identity,"snapshot",self.bound,
            Finding(negative=frozenset({2})),Finding(),Finding()),info))
        self.assertEqual(self.observe(self.row),[])
