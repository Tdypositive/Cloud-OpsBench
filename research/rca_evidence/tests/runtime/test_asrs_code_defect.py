"""Explicit code routes and scoped acquisition, with no invented causal evidence."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from asrs_code_defect import CAUSES,code_conditions,listed_source_inquiries
from asrs_snapshot import evaluate_snapshot
from evidence_ledger import EvidenceLedger
from native_semantic_acquisition import semantic_input_choices


def add(ledger,tool,args,raw,error=None):
    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name=tool,
        action_input=args,observation=raw,error=error))


def listing(app="demo"):
    return json.dumps({"service":app,"root":"code/"+app,"files":[{"path":"main.go"},{"path":"helper.go"}]})


def manifest(name="demo",namespace="boutique"):
    return "kind: Deployment\nmetadata:\n  name: "+name+"\n  namespace: "+namespace+"\nspec:\n  replicas: 1\n"


class CodeDefectTest(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")

    def candidate(self,cause="code_busy_loop",target="app/demo"):
        return code_conditions(self.ledger,{"root_cause":cause,"fault_object":target},observable=True)

    def test_all_public_code_causes_route_even_without_rule_table(self):
        self.assertEqual(len(CAUSES),8)
        for cause in CAUSES:
            c,info=evaluate_snapshot(self.ledger,{"root_cause":cause,"fault_object":"app/demo"},None,{},observable=True)
            self.assertEqual(info["validator"],"snapshot_code_defect_context")
            self.assertTrue(all(v=="unknown" for v in c.conditions.values()))

    def test_listing_is_anchor_not_deployment_proof(self):
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        c,i=self.candidate()
        self.assertEqual(c.conditions["B"],"unknown")
        self.assertEqual({o["tool"] for o in i["next_checks"]},{"GetAppYAML","DescribeResource"})
        self.assertTrue(all(o["basis"]==1 for o in i["next_checks"]))
        self.assertEqual(len(listed_source_inquiries(self.ledger)[0]),2)

    def test_scoped_alert_enables_binding_read_without_source_listing(self):
        from pydantic import BaseModel
        from advisor_plan import admit_read_batch
        class AppArgs(BaseModel):
            app_name: str
        class ResourceArgs(BaseModel):
            namespace: str
            resource_type: str
            name: str
        registry={"GetAppYAML":SimpleNamespace(args_schema=AppArgs),
                  "DescribeResource":SimpleNamespace(args_schema=ResourceArgs)}
        for app in ("demo","renamed"):
            self.ledger=EvidenceLedger("boutique")
            raw={"status":"has_anomalies","alert_count":2,"alerts":[
                {"type":"Service","name":app,"status":"ABNORMAL",
                 "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
                 "evidence":["LATENCY_DEGRADATION [Slow Response] | increased"]},
                {"type":"Node","name":"other","status":"ABNORMAL",
                 "time_range":"invalid","evidence":["unknown"]}]}
            add(self.ledger,"GetAlerts",{},json.dumps(raw))
            for cause in CAUSES:
                c,i=self.candidate(cause,target="app/"+app)
                self.assertTrue(all(v=="unknown" for v in c.conditions.values()))
                self.assertEqual(i["next_check_obligations"],["B"])
                admitted,rejected=admit_read_batch(i["next_checks"],self.ledger,registry)
                self.assertFalse(rejected)
                self.assertEqual(len(admitted),2)
            self.assertFalse(self.candidate(target="app/foreign")[1]["next_checks"])
            add(self.ledger,"GetAppYAML",{"app_name":app},manifest(app))
            c,i=self.candidate(target="app/"+app)
            self.assertEqual(c.binding.positive,{2})
            self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
            self.assertFalse(i["next_checks"])

    def test_alert_binding_anchor_rejects_bad_and_conflicting_scope(self):
        from asrs_code_defect import scoped_alert_binding_anchor
        raw={"status":"has_anomalies","alert_count":1,"alerts":[
            {"type":"Service","name":"demo","status":"ABNORMAL",
             "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
             "evidence":["LATENCY_DEGRADATION [Slow Response] | increased"]}]}
        add(self.ledger,"GetAlerts",{},json.dumps(raw|{"alert_count":2}))
        self.assertIsNone(scoped_alert_binding_anchor(self.ledger,"demo"))
        self.ledger=EvidenceLedger("boutique")
        add(self.ledger,"GetAlerts",{},json.dumps(raw))
        self.assertEqual(scoped_alert_binding_anchor(self.ledger,"demo"),1)
        self.assertIsNone(scoped_alert_binding_anchor(self.ledger,"other"))
        add(self.ledger,"GetAlerts",{},json.dumps(raw|{"alert_count":0,"alerts":[]}))
        self.assertIsNone(scoped_alert_binding_anchor(self.ledger,"demo"))
        self.assertFalse(self.candidate()[1]["next_checks"])

    def test_binding_and_material_reads_not_mechanism_or_link_proof(self):
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        c,i=self.candidate()
        self.assertEqual(c.conditions["B"],"supported")
        self.assertEqual(i["semantic_source_checks"][0]["tool"],"ListCodeFiles")
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo\nfunc f() { for {} }")
        c,i=self.candidate()
        self.assertEqual([o["arguments"]["file_path"] for o in i["semantic_source_checks"]],["helper.go"])
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        c,i=self.candidate()
        self.assertEqual(i["code_review_readiness"],"displayed_sources_available_not_causal_proof")
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
        self.assertEqual(listed_source_inquiries(self.ledger),[])

    def test_unattempted_recent_logs_are_scoped_semantic_input(self):
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo")
        add(self.ledger,"GetAlerts",{},"No active metric anomalies detected at this time.")
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},"No error logs found for demo in boutique namespace.")
        c,i=self.candidate()
        self.assertEqual([(o["tool"],o["arguments"]) for o in i["next_checks"]],
            [("GetRecentLogs",{"namespace":"boutique","service_name":"demo"})])
        self.assertEqual([c.conditions[k] for k in "MLX"],["unknown"]*3)
        add(self.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"demo"},"No recent logs found for demo in boutique namespace.")
        self.assertFalse(self.candidate()[1]["next_checks"])

    def test_wrong_app_and_conflicting_inputs_do_not_qualify(self):
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest("other"))
        self.assertEqual(self.candidate()[0].conditions["B"],"unknown")
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package other")
        c,i=self.candidate()
        self.assertEqual(c.conditions["M"],"conflict")
        self.assertFalse(i.get("semantic_source_checks"))
        self.assertEqual(listed_source_inquiries(self.ledger),[])
        self.assertTrue(all(v=="unknown" for v in self.candidate(target="node/demo")[0].conditions.values()))

    def test_scoped_pod_identity_and_oom_source_inquiry_are_not_causal_proof(self):
        from asrs_code_defect import oom_source_inquiries
        pod=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
             "Status: Running\nControlled By: ReplicaSet/demo-123\n"
             "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        args={"resource_type":"pods","namespace":"boutique","name":"demo-123"}
        add(self.ledger,"DescribeResource",args,pod)
        c,i=self.candidate()
        self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        self.assertEqual(c.binding.positive,{1})
        offers=oom_source_inquiries(self.ledger)
        self.assertEqual(len(offers),1)
        self.assertEqual(offers[0][0]["tool"],"ListCodeFiles")
        self.assertEqual(offers[0][0]["basis"],1)
        self.assertEqual(oom_source_inquiries(self.ledger,"foreign"),[])
        add(self.ledger,"DescribeResource",args,pod.replace("app=demo","app=foreign"))
        self.assertEqual(self.candidate()[0].conditions["B"],"conflict")
        self.assertEqual(oom_source_inquiries(self.ledger),[])

    def test_source_inventory_plan_without_invented_candidate(self):
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        offers=listed_source_inquiries(self.ledger)
        from cdea_actions import Check
        choices={str(i):(Check("validator_read",o["tool"],o["arguments"]),{1})
                 for i,o in enumerate(offers[0])}
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(choices,False)):
            result=semantic_input_choices([],self.ledger,None,2,scoped_source_offers=offers)
        self.assertEqual(len(result[1]),2)
        self.assertTrue(all(not (c.condition_groups or c.decision_groups or c.competition_groups)
                            for c in result[1]))


if __name__=="__main__":
    unittest.main()
