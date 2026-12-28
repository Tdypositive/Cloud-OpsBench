import json
import unittest
from pydantic import BaseModel
from types import SimpleNamespace
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add,listing,manifest
from incident_dependency_inputs import incident_dependency_inquiries
from native_semantic_acquisition import scoped_effect_inquiries
from asrs_code_defect import code_conditions
from native_stop_recovery import reachability
from advisor_plan import admit_read_batch

class DependencyArgs(BaseModel):
    service_name:str

class IncidentDependencyTests(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        self.registry={"GetServiceDependencies":SimpleNamespace(args_schema=DependencyArgs)}
        self.alert={"status":"has_anomalies","alert_count":1,"alerts":[
            {"request_method":"GET","business_action":"fetch","entry_service":"entry",
             "url":"/items","occurrences":1,"raw_error":"request failed"}]}
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        add(self.ledger,"GetAlerts",{},json.dumps(self.alert))

    def test_observed_entry_first_and_cdea_admission(self):
        offers=incident_dependency_inquiries(self.ledger)
        self.assertEqual([o["arguments"] for o in offers],[{"service_name":"entry"}])
        self.assertEqual(scoped_effect_inquiries(self.ledger),[offers])
        allowed,rejected=admit_read_batch(offers,self.ledger,self.registry)
        self.assertEqual(len(allowed),1)
        self.assertFalse(rejected)

    def test_failed_entry_is_not_retried_candidate_view_once(self):
        add(self.ledger,"GetServiceDependencies",{"service_name":"entry"},"Error: not recorded",error="unavailable")
        offers=incident_dependency_inquiries(self.ledger)
        self.assertEqual([o["arguments"] for o in offers],[{"service_name":"demo"}])
        add(self.ledger,"GetServiceDependencies",{"service_name":"demo"},"Error: not recorded")
        self.assertEqual(incident_dependency_inquiries(self.ledger),[])

    def test_conflicting_alerts_and_unbound_scope_block(self):
        self.assertEqual(incident_dependency_inquiries(self.ledger,"unobserved"),[])
        add(self.ledger,"GetAlerts",{},json.dumps(self.alert|{"alert_count":0}))
        self.assertEqual(incident_dependency_inquiries(self.ledger),[])

    def test_asrs_reports_association_not_competition(self):
        candidate,info=code_conditions(self.ledger,{"root_cause":"code_wrong_return","fault_object":"app/demo"},observable=True)
        gate={"decision":"abstain","terminal_status":"stalled","observable_competition":
              {"positive_or_unassessed_read_rivals":[],"pending_discriminative_reads":[]}}
        report=reachability([(candidate,info)],candidate.identity,self.ledger,self.registry,gate,remaining_tools=1)
        self.assertEqual(report["state"],"reachable")
        self.assertTrue(report["incident_association_goals"])
        self.assertFalse(report.get("comparison_goals"))
        self.assertFalse(report["material_competition_pending"])
        self.assertEqual([candidate.conditions[k] for k in "MLX"],["unknown"]*3)

    def test_incomplete_source_never_opens_dependency_inquiry(self):
        ledger=EvidenceLedger("boutique")
        add(ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(ledger,"GetAlerts",{},json.dumps(self.alert))
        self.assertEqual(incident_dependency_inquiries(ledger),[])
