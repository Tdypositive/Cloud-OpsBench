import json
import unittest
from types import SimpleNamespace
from pydantic import BaseModel
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add,listing,manifest
from test_incident_path_witness import tree,alert
from cdea_diagnostic_goals import (network_questions,incident_questions,incident_log_offers,
    relevant_listed_sources,diagnostic_question_prompt)
from asrs_code_defect import listed_source_inquiries
from native_semantic_acquisition import semantic_input_choices


def signal(kind,name,evidence,window="2025-12-25 23:59:00 ~ 2025-12-26 00:01:00"):
    return {"type":kind,"name":name,"status":"ABNORMAL","time_range":window,"evidence":evidence}

def network_ledger():
    ledger=EvidenceLedger("boutique")
    rows=[signal("Node","host-x",["NETWORK_QUALITY_DEGRADED [TCP Retransmission] | observed"]),
          signal("Service","demo",["LATENCY_DEGRADATION [Slow Response] | increased"])]
    add(ledger,"GetAlerts",{},json.dumps({"status":"has_anomalies","alert_count":len(rows),"alerts":rows}))
    return ledger


class DiagnosticGoalsTests(unittest.TestCase):
    def test_network_scope_is_question_not_refutation(self):
        ledger=network_ledger()
        q,=network_questions(ledger)
        self.assertEqual(q["retransmission_scopes"],["node/host-x"])
        self.assertEqual(q["latency_scopes"],["app/demo"])
        self.assertEqual(q["basis_refs"],[1])
        self.assertIn("not_logical_conflict",q["scope"])
        self.assertIn("not root causes",diagnostic_question_prompt(ledger))
        self.assertEqual(len(ledger.entries),1)
        add(ledger,"GetAlerts",{},"unavailable")
        self.assertEqual(network_questions(ledger),[])

    def test_listing_only_deferred_but_resource_comparison_preserved(self):
        ledger=network_ledger()
        add(ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        batches=listed_source_inquiries(ledger)
        self.assertEqual(len(batches),1)
        self.assertEqual(relevant_listed_sources(ledger,batches),[])
        pod=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
             "Status: Running\nControlled By: ReplicaSet/demo-123\n"
             "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        add(ledger,"DescribeResource",{"resource_type":"pods","namespace":"boutique","name":"demo-123"},pod)
        self.assertEqual(relevant_listed_sources(ledger,batches),batches)

    def test_listing_without_network_question_preserves_existing_policy(self):
        ledger=EvidenceLedger("boutique")
        add(ledger,"ListCodeFiles",{"app_name":"renamed"},listing("renamed"))
        batches=listed_source_inquiries(ledger)
        self.assertEqual(relevant_listed_sources(ledger,batches),batches)

    def incident(self,topology=True):
        ledger=EvidenceLedger("boutique")
        add(ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo")
        add(ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        add(ledger,"GetAlerts",{},alert())
        if topology:
            add(ledger,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── demo"))
        return ledger

    def test_request_log_requires_actual_path_and_registered_novel_action(self):
        ledger=self.incident()
        q,=incident_questions(ledger)
        self.assertEqual(q["basis_refs"],[5,6])
        offer,=incident_log_offers(ledger)
        self.assertEqual(offer["arguments"],{"namespace":"boutique","service_name":"entry"})
        class LogArgs(BaseModel):
            namespace:str
            service_name:str
        registry={"GetErrorLogs":SimpleNamespace(args_schema=LogArgs)}
        self.assertIsNotNone(semantic_input_choices([],ledger,registry,1,scoped_source_offers=[[offer]]))
        self.assertIsNone(semantic_input_choices([],ledger,{},1,scoped_source_offers=[[offer]]))
        self.assertIsNone(semantic_input_choices([],ledger,registry,0,scoped_source_offers=[[offer]]))
        add(ledger,"GetErrorLogs",offer["arguments"],"unavailable",error="failed")
        self.assertEqual(incident_log_offers(ledger),[])
        self.assertEqual(incident_log_offers(self.incident(False)),[])

    def test_conflicting_or_unrelated_topology_does_not_open_log(self):
        ledger=self.incident()
        add(ledger,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── unrelated"))
        self.assertEqual(incident_log_offers(ledger),[])
