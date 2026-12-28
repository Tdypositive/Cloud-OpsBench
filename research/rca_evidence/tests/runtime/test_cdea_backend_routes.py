"""Use native Pod, owner and Service receipts to project replica-local facts."""
import json
from types import SimpleNamespace as NS
import unittest

from cdea_backend_routes import endpoint_list
from cdea_online_state import MARKER, OnlineLedger
import test_asrs_workload as workload


class BackendRouteTests(unittest.TestCase):
    def fixture(self, duplicate=False):
        f=workload.WorkloadTest()
        f.setUp()
        f.ledger=OnlineLedger("demo")
        f.append("pods",f.name,f.running)
        second=f.running.replace("app-rs-p","app-rs-q").replace("8080","9090")
        if not duplicate:
            second=second.replace("10.0.0.1","10.0.0.2")
        f.append("pods","app-rs-q",second)
        f.owners()
        return f

    def project(self,f):
        body=f.ledger.project(NS(tools=NS(remaining=5),registry={}),5,set())
        return json.JSONDecoder().raw_decode(body.split(MARKER,1)[1])[0]

    def test_distinct_replica_facts_reach_next_prompt_and_are_not_generalized(self):
        f=self.fixture()
        f.service(endpoint="10.0.0.1:8080,10.0.0.2:8080")
        row,=self.project(f)["captured_backend_routes"]["changed"]
        self.assertEqual(row["matched_endpoint_count"],2)
        self.assertEqual(row["unmatched_endpoint_count"],0)
        self.assertEqual([(x["pod"],x["ready_probe_port_matches"])
                          for x in row["inspected_backends"]],[("app-rs-p",True),("app-rs-q",False)])
        self.assertTrue(all(x["ready_probe_protocol_matches"] for x in row["inspected_backends"]))
        self.assertEqual(row["request_execution"],"unverified")
        self.assertEqual(row["listener_inventory"],"unverified")
        self.assertEqual(row["global_exclusion"],"not_inferred")
        self.assertFalse(f.ledger.state["candidate_sets"]["sets"])
        f.service(endpoint="10.0.0.1:8080,10.0.0.2:8080")
        self.assertNotIn("captured_backend_routes",self.project(f))

    def test_unmatched_endpoint_stays_visible_but_unattributed(self):
        f=self.fixture()
        f.service(endpoint="10.0.0.1:8080,10.0.0.9:8080")
        packet=self.project(f)["captured_backend_routes"]
        row,=packet["changed"]
        self.assertEqual((row["matched_endpoint_count"],row["unmatched_endpoint_count"]),(1,1))
        self.assertEqual([p["pod"] for p in row["inspected_backends"]],["app-rs-p"])
        f.service(endpoint="10.0.0.1:8080,10.0.0.2:8080")
        self.assertEqual(self.project(f)["captured_backend_routes"]["withdrawn"],["app/app"])

    def test_ambiguous_duplicate_address_or_truncated_list_cannot_bind(self):
        f=self.fixture(duplicate=True)
        f.service(endpoint="10.0.0.1:8080")
        self.assertNotIn("captured_backend_routes",self.project(f))
        f=self.fixture()
        f.service(endpoint="10.0.0.1:8080,10.0.0.2:8080 + 1 more...")
        self.assertNotIn("captured_backend_routes",self.project(f))
        self.assertEqual(endpoint_list("[2001:db8::1]:8080"),[("2001:db8::1",8080)])
