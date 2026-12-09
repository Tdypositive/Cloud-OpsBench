import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from pydantic import BaseModel
from cdea_dependency_plan import dependency_plan
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add,manifest


class AppArgs(BaseModel):
    app_name:str


class ServiceArgs(BaseModel):
    service_name:str


class LogsArgs(BaseModel):
    namespace:str
    service_name:str


def registry(*names):
    schemas={"GetAppYAML":AppArgs,"GetServiceDependencies":ServiceArgs,
             "GetErrorLogs":LogsArgs,"GetRecentLogs":LogsArgs,"GetAlerts":None}
    return {name:SimpleNamespace(args_schema=schemas[name]) for name in names}


def alert(ledger):
    add(ledger,"GetAlerts",{},json.dumps({"status":"has_anomalies","alert_count":1,"alerts":[
        {"type":"Service","name":"demo","status":"ABNORMAL",
         "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
         "evidence":["LATENCY_DEGRADATION [Slow Response] | observed"]}]}))


class DependencyPlanTests(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        self.registry=registry("GetAlerts","GetAppYAML","GetServiceDependencies","GetErrorLogs","GetRecentLogs")

    def test_no_unobserved_scope(self):
        self.assertIsNone(dependency_plan(self.ledger,self.registry,5)["wire"])

    def test_real_deferred_dependencies_and_replan(self):
        alert(self.ledger)
        plan=dependency_plan(self.ledger,self.registry,3)
        self.assertEqual(plan["wire"]["tool"],"GetAppYAML")
        self.assertGreaterEqual(plan["deferred_actions"],2)
        self.assertIn("scope_observed:demo",plan["decision"]["verified_slots"])
        self.assertNotIn("identity_validated:demo",plan["decision"]["verified_slots"])
        downstream=[r for r in plan["decision"]["pool"] if r["missing_prerequisites"]]
        self.assertTrue(downstream)
        self.assertTrue(all(r["missing_prerequisites"]==["identity_validated:demo"] for r in downstream))
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        plan=dependency_plan(self.ledger,self.registry,2)
        self.assertIn("identity_validated:demo",plan["decision"]["verified_slots"])
        self.assertIn(plan["wire"]["tool"],{"GetServiceDependencies","GetErrorLogs","GetRecentLogs"})
        self.assertEqual(plan["deferred_actions"],0)

    def test_failed_identity_not_promoted(self):
        alert(self.ledger)
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},"unavailable",error="failed")
        plan=dependency_plan(self.ledger,self.registry,3)
        self.assertIsNone(plan["wire"])
        self.assertGreater(plan["deferred_actions"],0)

    def test_budget_and_registered_scope(self):
        alert(self.ledger)
        self.assertIsNone(dependency_plan(self.ledger,self.registry,0)["wire"])
        self.assertIsNone(dependency_plan(self.ledger,registry("GetServiceDependencies"),10)["wire"])

    def test_same_channel_attempt_exhausted(self):
        alert(self.ledger)
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},"unavailable",error="failed")
        add(self.ledger,"GetServiceDependencies",{"service_name":"demo"},"unavailable",error="failed")
        self.assertIsNone(dependency_plan(self.ledger,self.registry,5)["wire"])

    def test_no_cross_scope_binding_or_conflict_promotion(self):
        alert(self.ledger)
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest()+"\n# changed snapshot")
        self.assertIsNone(dependency_plan(self.ledger,self.registry,5)["wire"])

    def test_runtime_fallback_only_on_recovery(self):
        from native_cdea_acquisition import NativeCDEA
        alert(self.ledger)
        planner=NativeCDEA(self.ledger,SimpleNamespace(remaining=5),self.registry,None,{})
        with patch.object(planner,"_plan",return_value=(None,0)), patch.object(planner,"_dependency_recovery",return_value={"status":"read"}) as recovery:
            self.assertIsNone(planner._acquire({},3,recovery=False))
            recovery.assert_not_called()
            self.assertEqual(planner._acquire({},3,recovery=True),{"status":"read"})
            recovery.assert_called_once()


if __name__=="__main__":
    unittest.main()
