import json
import unittest
from copy import deepcopy
from hashlib import sha256
import test_asrs_source_only_stop as fixtures
from test_asrs_code_defect import add
from asrs_incident_bounded_review import prepare,validate_response
from performance_semantic_review import digest

class BoundedIncidentReviewTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TerminalSourceAssessmentTests()
        self.f.setUp()
        add(self.f.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"entry"},
            json.dumps({"total_log_count":1,"total_errors":1,"patterns":[{"count":1,"sample":"Request to demo failed"}]}))
        add(self.f.ledger,"GetServiceDependencies",{"service_name":"entry"},"entry calls demo")
        self.review=self.f.review("code_busy_loop")

    def prepare(self,review=None,**kwargs):
        f=self.f
        return prepare(f.ledger,f.c,f.i,kwargs.get("gate",f.gate),f.plan,
                       self.review if review is None else review,f.reach,
                       symptom=kwargs.get("symptom","Service availability disruption"))

    def test_prepare_keeps_source_agreement_separate_from_incident_association(self):
        out=self.prepare()
        self.assertEqual(out["status"],"ready_for_incident_review")
        p=out["packet"]
        self.assertEqual(p["conditions"]["L"],"unknown")
        self.assertTrue(p["source_indications"])
        self.assertFalse(any(r["tool"]=="GetSourceCode" for r in p["observations"]))
        self.assertEqual(p["packet_id"],digest({k:v for k,v in p.items() if k!="packet_id"}))

    def test_mismatch_staleness_and_conflict_block_preparation(self):
        for r in (self.f.review("code_artificial_delay"),self.review|{"packet_id":"stale"},
                  self.review|{"unknown_source_count":1}):
            self.assertIsNone(self.prepare(r)["packet"])
        self.assertIsNone(self.prepare(gate=self.f.gate|{"material_rivals":["rival"]})["packet"])
        self.assertIsNone(self.prepare(symptom="")["packet"])

    def packet(self):
        observations=[{"ref":7,"tool":"GetErrorLogs","arguments":{"service_name":"entry"},
                       "observation":"Request to demo failed"},
                      {"ref":8,"tool":"GetServiceDependencies","arguments":{"service_name":"entry"},
                       "observation":"[Service]: entry (Entrypoint)\n[Upstream (Called By)]: none\n[Downstream (Calls)]:\nentry\n└── demo"},
                      {"ref":9,"tool":"GetAppYAML","arguments":{"app_name":"demo"},
                       "observation":"name: demo"},
                      {"ref":10,"tool":"GetAlerts","arguments":{},"observation":json.dumps({
                          "status":"has_anomalies","alert_count":1,"alerts":[{"request_method":"GET",
                          "business_action":"fetch","entry_service":"entry","url":"/items","occurrences":1,
                          "raw_error":"Request to demo failed"}]})}]
        for r in observations:
            r["observation_sha256"]=sha256(r["observation"].encode()).hexdigest()
        body={"schema":"bounded_incident_review_v1","candidate":"code_busy_loop@app/demo",
              "observations":observations,"symptom":"Service unavailable"}
        return dict(body,packet_id=digest(body))

    def response(self,p):
        return {"packet_id":p["packet_id"],"verdict":"incident_association_supported",
            "relation":"observed_dependency_path","material_alternative_present":False,
            "citations":[{"ref":10,"role":"incident","quote":"Request to demo failed"},
                         {"ref":8,"role":"linkage","quote":"└── demo"}],
            "rationale":"A positive failure and observed dependency support incident association."}

    def test_indirect_association_requires_exact_two_receipts_and_never_accepts(self):
        p=self.packet()
        r=self.response(p)
        result=validate_response(p,r)
        self.assertTrue(result["eligible_for_bounded_decision_study"])
        self.assertFalse(result["native_acceptance_authorized"])
        self.assertIsNone(validate_response(p,r|{"citations":r["citations"][:1]}))
        self.assertIsNone(validate_response(p,r|{"material_alternative_present":True}))
        self.assertIsNone(validate_response(p,r|{"packet_id":"stale"}))

    def test_fabricated_quote_or_identity_only_is_rejected(self):
        p=self.packet()
        r=self.response(p)
        self.assertIsNone(validate_response(p,r|{"citations":[{"ref":9,"role":"incident","quote":"name: demo"}]}))
        forged=deepcopy(r)
        forged["citations"][0]["quote"]="invented error"
        self.assertIsNone(validate_response(p,forged))
        self.assertIsNone(validate_response(p|{"symptom":"changed"},r))

    def test_direct_scope_and_unknown(self):
        p=self.packet()
        r=self.response(p)
        direct=r|{"relation":"direct_observation","citations":[{"ref":7,"role":"incident","quote":"Request to demo failed"}]}
        self.assertTrue(validate_response(p,direct)["eligible_for_bounded_decision_study"])
        direct["citations"][0]["quote"]="failed"
        self.assertIsNone(validate_response(p,direct))
        unknown=r|{"verdict":"undetermined","relation":"undetermined","citations":[]}
        self.assertFalse(validate_response(p,unknown)["eligible_for_bounded_decision_study"])
