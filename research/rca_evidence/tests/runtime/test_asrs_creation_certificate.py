"""Independent synthetic creation-certificate and acquisition tests."""
import unittest
from types import SimpleNamespace
from pydantic import BaseModel
from asrs_creation_certificate import derive, read_plan, rejection, DOMAIN, QUOTAS, ACCOUNT
from asrs_decision import Candidate, Finding
from asrs_bounded import bounded_certificate, graded_decide

CPU = "namespace_cpu_quota_exceeded"
MEMORY = "namespace_memory_quota_exceeded"
PODS = "namespace_pod_quota_exceeded"


class CreationCertificateTest(unittest.TestCase):
    def setUp(self):
        self.positive = Finding(frozenset({1,2}))
        self.candidate = Candidate(CPU+"@namespace/demo","snapshot",self.positive,self.positive,self.positive,Finding())
        self.event = {"mechanisms":[CPU],"quota_dimensions":["requests.cpu"],"source":2,
                      "last_displayed_age_seconds":[9,11],"definitely_older_than_an_observed_rejection":False}
        self.old = {"mechanisms":[ACCOUNT],"quota_dimensions":[],"source":2,
                    "last_displayed_age_seconds":[99,101],"definitely_older_than_an_observed_rejection":True}
        self.line = 'Warning FailedCreate 10s controller Error creating: pods "app-rs-a" is forbidden: exceeded quota: q, requested: requests.cpu=1000m, used: requests.cpu=2, limited: requests.cpu=2'
        self.info = {"validator":"snapshot_quota","competition_scope_key":["creation","demo","app","app-rs"],
            "known_rival_causes":sorted({ACCOUNT,MEMORY,PODS}),"deployment":"app","replicaset":"app-rs",
            "locally_linked_mechanisms":[CPU],"configured_account":"acct","recorded_rejections":[self.old,self.event],
            "current_context":{"configured_account_present_refs":[3]},
            "quota_capture_context":{"state":"cross_checked_displayed_inventory","refs":[1,2,4,5],
              "dimensions":["requests.cpu"],"quota_values":{"q":{"requests.cpu":["2000m","2"]}}}}
        self.ledger = SimpleNamespace(namespace="demo", entries=[{"tool":"DescribeResource","step":3,
            "status":"observed","args":{"resource_type":"serviceaccounts","namespace":"demo","name":"acct"}}],
            steps=[SimpleNamespace(observation="Name: acct\nNamespace: demo\n")])
        self.view = {"shortfall":True,"replica":SimpleNamespace(id=2),"binding":self.positive,
            "readout":{"failed_create":["older account failure",self.line]}}
    def derive(self):
        derive(self.ledger,CPU,self.view,self.info["recorded_rejections"],[self.event],"acct",self.info)
    def test_current_witnesses_and_historical_rejection(self):
        self.derive()
        cert = bounded_certificate(self.candidate,self.info)
        self.assertEqual(cert["domain"],DOMAIN)
        self.assertEqual(cert["global_exclusion"],"unknown")
        self.assertEqual(cert["coverage_refs"],[1,2,3,4,5])
        self.assertEqual(set(cert["rival_counterwitnesses"]),{ACCOUNT,MEMORY,PODS})
        rival = Candidate(ACCOUNT+"@app/app","snapshot",self.positive,self.positive,Finding(),Finding())
        detail = dict(self.info,validator="snapshot_account")
        result = graded_decide([(self.candidate,self.info),(rival,detail)],proposed=self.candidate.identity,
            format_valid=True,remaining_tools=0,remaining_models=0)
        self.assertEqual(result["decision"],"accept")
        self.assertEqual(len(result["historical_competitors"]),1)
        relation = next(r for r in result["rival_matrix"] if r.get("candidate")==rival.identity)
        self.assertEqual(relation["relation_state"],"historical")
        self.assertEqual(relation["stop_obligation"],"certificate_required")
        # The same historical event without a current positive account read
        # remains a material blocking competitor.
        missing=dict(detail,current_context={})
        blocked=graded_decide([(self.candidate,self.info),(rival,missing)],proposed=self.candidate.identity,
            format_valid=True,remaining_tools=0,remaining_models=0)
        self.assertEqual(blocked["decision"],"abstain")
        self.assertIn(rival.identity,blocked["material_rivals"])
    def test_wrong_quota_or_competing_dimension_or_missing_account_not_certificate(self):
        for variant in ("quota_changed","other_dimension","account_missing","overlap","wrong_identity"):
            with self.subTest(variant=variant):
                self.setUp()
                if variant=="quota_changed": self.info["quota_capture_context"]["quota_values"]["q"]["requests.cpu"]=["0","2"]
                if variant=="other_dimension":
                    self.info["quota_capture_context"]["quota_values"]["q"]["requests.memory"]=["1Gi","2Gi"]
                    self.info["quota_capture_context"]["dimensions"].append("requests.memory")
                if variant=="account_missing": self.ledger.entries[0]["status"]="unknown"
                if variant=="overlap": self.old["definitely_older_than_an_observed_rejection"]=False
                if variant=="wrong_identity": self.ledger.steps[0].observation="Name: other\nNamespace: demo\n"
                self.derive()
                self.assertIsNone(bounded_certificate(self.candidate,self.info))
    def test_unverified_inventory_only_offers_reads(self):
        self.info["quota_capture_context"]={"state":"inventory_unavailable","next_checks":[
            {"tool":"GetResources","arguments":{"resource_type":"resourcequota","namespace":"demo"},
             "basis":2,"supports":"Quota inventory is displayed.","challenges":"No quota inventory is established."}]}
        self.derive()
        self.assertNotIn("bounded_discrimination",self.info)
        self.assertEqual(self.info["graded_creation_minimum_reads"],2)
    def test_quota_rejection_dimensions_and_units(self):
        self.assertEqual(rejection(self.line,CPU)["requested"],"1")
        self.assertIsNone(rejection(self.line,MEMORY))
        self.assertIsNone(rejection(self.line.replace("used: requests.cpu=2","used: requests.cpu=0"),CPU))
        self.assertIsNone(rejection(self.line.replace("limited: requests.cpu","limited: limits.cpu"),CPU))

if __name__ == "__main__":
    unittest.main()
