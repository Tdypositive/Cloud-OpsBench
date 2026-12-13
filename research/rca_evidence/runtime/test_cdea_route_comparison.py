"""Verify the route certificate through real native validator and projection."""
import json
from types import SimpleNamespace as NS
import unittest

from asrs_workload import SELECTOR, PORT, PROTOCOL
from cdea_online_state import MARKER, OnlineLedger
import test_asrs_workload as workload


class RouteComparisonTests(unittest.TestCase):
    def fixture(self):
        f=workload.WorkloadTest()
        f.setUp()
        f.ledger=OnlineLedger("demo")
        f.append("pods",f.name,f.running)
        f.owners()
        return f

    def project(self,f):
        body=f.ledger.project(NS(tools=NS(remaining=5),registry={}),5,set())
        return json.JSONDecoder().raw_decode(body.split(MARKER,1)[1])[0]

    def test_same_backend_selector_and_protocol_each_discriminate_only_local_settings(self):
        for cause,kwargs,rivals in ((SELECTOR,dict(selector="other=app",endpoint=""),{PORT,PROTOCOL}),
                                     (PROTOCOL,dict(proto="UDP"),{PORT,SELECTOR})):
            with self.subTest(cause=cause):
                f=self.fixture()
                self.assertNotIn("verified_local_route_comparison",self.project(f))
                f.service(**kwargs)
                row,=self.project(f)["verified_local_route_comparison"]
                self.assertEqual(row["locally_supported"],cause+"@app/app")
                self.assertEqual(row["new_refs"],[4])
                self.assertEqual(row["receipt_refs"],[1,2,3,4])
                self.assertEqual(set(x["candidate"] for x in row["local_counterwitnesses"]),
                                 {r+"@app/app" for r in rivals})
                self.assertEqual(row["request_failure"],"unverified")
                self.assertEqual(row["global_exclusion"],"not_inferred")
                for r in rivals:
                    self.assertEqual(f.ledger.state["V"][r+"@app/app"]["L"],"unknown")
                self.assertEqual(f.ledger.state["V"][cause+"@app/app"]["X"],"unknown")
                f.service(**kwargs)
                self.assertNotIn("verified_local_route_comparison",self.project(f))

    def test_probe_port_mismatch_without_listener_coverage_cannot_proxy_request_impact(self):
        f=self.fixture()
        f.service(port=9999,endpoint="10.0.0.1:9999")
        self.assertNotIn("verified_local_route_comparison",self.project(f))
        self.assertEqual(f.ledger.state["V"][PORT+"@app/app"]["L"],"unknown")

    def test_conflicting_same_request_withdraws_certificate_before_delivery(self):
        f=self.fixture()
        f.service(proto="UDP")
        f.service(proto="TCP")
        self.assertNotIn("verified_local_route_comparison",self.project(f))
        self.assertEqual(f.ledger.state["V"][PROTOCOL+"@app/app"]["B"],"conflict")
