import json
import unittest
from local_source_probe import leads,request_file
from test_asrs_code_defect import add
from evidence_ledger import EvidenceLedger


class LocalProbe(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("shop")
        self.row=dict(type="Service",name="cart",status="ABNORMAL",
            time_range="2026-01-01 01:00:00 ~ 2026-01-01 01:02:00",
            evidence=["RESOURCE_SATURATION [cpu_cfs] | Val=1s throttled",
                      "RESOURCE_SATURATION [cpu] | Normal=1 cores -> Current=2 cores (+100%)",
                      "LATENCY_DEGRADATION [Slow Response] | p99latency: Normal=1ms -> Current=3ms (+200%)"])

    def signal(self,*rows):
        add(self.ledger,"GetAlerts",{},json.dumps(dict(status="has_anomalies",alert_count=len(rows),alerts=rows)))
        return leads(self.ledger)

    def test_no_request_needed(self):
        self.assertEqual(self.signal(self.row)["resource"],"cart")

    def test_no_join_between_alerts(self):
        self.assertNotIn("resource",self.signal(dict(self.row,evidence=self.row["evidence"][:2]),
                                               dict(self.row,evidence=self.row["evidence"][2:])))

    def test_duplicate_or_ambiguous(self):
        self.assertNotIn("resource",self.signal(self.row,dict(self.row,name="orders")))

    def test_conflict(self):
        self.signal(self.row)
        self.assertFalse(self.signal(dict(self.row,name="other")))

    def test_latency_only(self):
        self.assertNotIn("resource",self.signal(dict(self.row,evidence=self.row["evidence"][2:])))

    def test_write_increase(self):
        evidence=["FILESYSTEM_WRITE_SURGE [fs_write_bytes] | Normal=0B/s -> Current=20B/s (New Spike) | Peak=30B/s"]
        self.assertEqual(self.signal(dict(self.row,evidence=evidence))["signals"],["write_surge"])

    def test_ambiguous_roles(self):
        data=dict(service="cart",root="code/cart",files=[dict(path=p,description="request handlers")
                                                       for p in ("first.go","other.go")])
        self.assertIsNone(request_file(json.dumps(data),"cart"))
        data["files"][0]["description"]="diagnostic helper"
        self.assertEqual(request_file(json.dumps(data),"cart"),"other.go")
        self.assertIsNone(request_file(json.dumps(data),"other"))
