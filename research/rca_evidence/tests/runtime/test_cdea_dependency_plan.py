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


class DescribeArgs(BaseModel):
    namespace:str
    resource_type:str
    name:str


class ServiceArgs(BaseModel):
    service_name:str


class LogsArgs(BaseModel):
    namespace:str
    service_name:str


def registry(*names):
    schemas={"GetAppYAML":AppArgs,"DescribeResource":DescribeArgs,"GetServiceDependencies":ServiceArgs,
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
        self.assertEqual(dependency_plan(self.ledger,self.registry,0),dependency_plan(self.ledger,self.registry,10))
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


class DependencyContinuationTests(unittest.TestCase):
    # The fixture supplies tool returns, not fabricated planner states.
    # The actual native recovery/charging/receipt-validation code runs.
    def scenario(self, *, valid=True, budget=2, direct=False, block_material=False):
        from native_cdea_acquisition import NativeCDEA
        from native_treatment import ChargedNativeTools
        from cdea_actions import Check
        ledger=EvidenceLedger("boutique")
        alert(ledger)
        names=["GetAlerts","GetErrorLogs", "GetAppYAML" if direct else "DescribeResource"]
        reg=registry(*names)
        calls=[]
        description=("Name: demo\nNamespace: boutique\nSelector: app=demo\n"
                     "Replicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n")
        def execute(tool,args):
            calls.append(tool)
            if tool=="GetErrorLogs":
                return {"observation":json.dumps({"total_log_count":2,"total_errors":1,
                          "patterns":[{"count":1,"sample":"request failed"}]}),"error":None}
            return {"observation":(manifest() if direct else description) if valid else "Error: unavailable",
                    "error":None}
        def append(ledger,tool,args,raw,error):
            ref=min([0]+[e["step"] for e in ledger.entries])-1
            ledger.append(SimpleNamespace(step_id=ref,action_name=tool,action_input=args,
                          observation=raw,error=error,action_type="tool"))
        tools=ChargedNativeTools(SimpleNamespace(execute=execute),budget)
        planner=NativeCDEA(ledger,tools,reg,None,{})
        import sys
        with patch.dict(sys.modules,{"shared_gap_loop":SimpleNamespace(append_observation=append)}):
            with patch.object(planner,"_plan",return_value=(None,0)):
                first=planner.recover("extended_investigation_without_new_evidence",3)
            if block_material:
                check=Check("validator_read","GetErrorLogs",{"namespace":"boutique","service_name":"demo"})
                with patch.object(planner,"_plan",return_value=(("material",[check],[1]),0)), patch.object(planner,"_material_recovery_checks",return_value=[check]):
                    second=planner.complete_dependency_path(first,3)
            else:
                with patch.object(planner,"_plan",return_value=(None,0)):
                    second=planner.complete_dependency_path(first,3)
                    self.assertIsNone(planner.complete_dependency_path(first,3))
        return planner,calls,first,second

    def test_real_identity_return_unlocks_exact_deferred_action(self):
        planner,calls,first,second=self.scenario()
        self.assertEqual(calls,["DescribeResource","GetErrorLogs"])
        self.assertEqual(planner.tools.calls,2)
        self.assertEqual([e["step"] for e in planner.ledger.entries],[1,-1,-2])
        self.assertEqual(second["receipt"]["status"],"observed")
        self.assertEqual(planner.records[-1]["trigger"],"conditional_dependency_continuation")
        self.assertEqual(planner.records[-1]["prerequisite_receipt"],-1)
        self.assertEqual(first["receipt"]["status"],"observed")

    def test_failed_prerequisite_never_unlocks_future_action(self):
        planner,calls,first,second=self.scenario(valid=False)
        self.assertEqual(calls,["DescribeResource"])
        self.assertNotEqual(first["receipt"]["status"],"observed")
        self.assertIsNone(second)

    def test_same_dependency_plan_only_execution_truncated(self):
        full,_,_,_=self.scenario(budget=2)
        for limit in (0,1):
            planner,calls,first,second=self.scenario(budget=limit)
            self.assertEqual(calls,["DescribeResource"][:limit])
            self.assertEqual(len(planner.ledger.entries),1+limit)
            self.assertEqual(planner.records[0]["dependency_recovery"],full.records[0]["dependency_recovery"])
            self.assertEqual(planner.records[-1]["dependency_recovery"],full.records[limit]["dependency_recovery"])
            self.assertEqual(planner.records[-1]["status"],"execution_limit")
            self.assertIsNone(planner.records[-1]["read"])
            self.assertEqual(first is None,limit==0)
            self.assertIsNone(second)

    def test_completed_immediate_goal_does_not_force_another_read(self):
        planner,calls,first,second=self.scenario(direct=True)
        self.assertEqual(calls,["GetAppYAML"])
        self.assertIsNone(second)

    def test_material_native_goals_retain_priority(self):
        planner,calls,first,second=self.scenario(block_material=True)
        self.assertEqual(calls,["DescribeResource"])
        self.assertIsNone(second)


class ProactiveDependencyTests(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        self.registry=registry("GetAlerts","GetAppYAML","GetErrorLogs","GetServiceDependencies")

    def quantitative(self):
        add(self.ledger,"GetAlerts",{},json.dumps({"status":"has_anomalies","alert_count":1,"alerts":[
            {"type":"Service","name":"demo","status":"ABNORMAL",
             "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
             "evidence":["RESOURCE_SATURATION [cpu_cfs] | Val: 5.50s (Throttled)",
                         "RESOURCE_SATURATION [cpu core] | Normal=0.20 cores -> Current=0.80 cores (+300%)",
                         "LATENCY_DEGRADATION [Slow Response] | p99latency: Normal=10ms -> Current=40ms (+300%)"]}]}))

    def test_generic_latency_remains_recovery_only(self):
        alert(self.ledger)
        self.assertIsNone(dependency_plan(self.ledger,self.registry,5,proactive=True)["wire"])
        self.assertIsNotNone(dependency_plan(self.ledger,self.registry,5)["wire"])

    def test_quantitative_signal_only_admits_complementary_configuration(self):
        self.quantitative()
        plan=dependency_plan(self.ledger,self.registry,5,proactive=True)
        self.assertEqual(plan["wire"],{"tool":"GetAppYAML","arguments":{"app_name":"demo"}})
        self.assertEqual(plan["basis_refs"],[1])
        self.assertEqual(len(plan["decision"]["branches"]),1)
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        self.assertIsNone(dependency_plan(self.ledger,self.registry,5,proactive=True)["wire"])

    def test_exact_scoped_oom_without_source_listing(self):
        add(self.ledger,"DescribeResource",{"resource_type":"pods","namespace":"boutique","name":"demo-123"},
            "Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
            "Status: Running\nControlled By: ReplicaSet/demo-123\n"
            "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        plan=dependency_plan(self.ledger,self.registry,5,proactive=True)
        self.assertEqual(plan["wire"],{"tool":"GetAppYAML","arguments":{"app_name":"demo"}})
        self.assertEqual(plan["basis_refs"],[1])

    def test_conflict_or_missing_registry_does_not_trigger(self):
        self.quantitative()
        self.assertIsNone(dependency_plan(self.ledger,registry("GetAlerts"),5,proactive=True)["wire"])
        alert(self.ledger)
        self.assertIsNone(dependency_plan(self.ledger,self.registry,5,proactive=True)["wire"])

    def test_fresh_native_path_respects_ordinary_plan_and_no_repeat(self):
        from native_cdea_acquisition import NativeCDEA
        self.quantitative()
        planner=NativeCDEA(self.ledger,SimpleNamespace(remaining=5),self.registry,None,{})
        with patch.object(planner,"_plan",return_value=(None,0)), patch.object(planner,"_dependency_recovery",return_value={"status":"read"}) as execute:
            self.assertEqual(planner.advance(2),{"status":"read"})
            self.assertIsNone(planner.advance(2))
            execute.assert_called_once()
            self.assertEqual(execute.call_args.kwargs["plan"]["wire"]["tool"],"GetAppYAML")

    def test_specific_resource_goal_precedes_unrelated_lexical_scope(self):
        from cdea_observation_goals import resource_comparison_goals
        self.quantitative()
        raw=json.loads(self.ledger.raw(1))
        raw["alerts"].append({"type":"Service","name":"aaa","status":"ABNORMAL",
            "time_range":"2025-12-25 23:59:00 ~ 2025-12-26 00:01:00",
            "evidence":["LATENCY_DEGRADATION [Slow Response] | observed"]})
        raw["alert_count"]=2
        ledger=EvidenceLedger("boutique")
        add(ledger,"GetAlerts",{},json.dumps(raw))
        self.assertEqual(resource_comparison_goals(ledger),{"demo":{"cpu":[1]}})
        plan=dependency_plan(ledger,self.registry,5)
        self.assertEqual(plan["wire"]["arguments"],{"app_name":"demo"})
        self.assertEqual(plan["decision"]["goal_priority"],"observed_dimension_comparison")
        self.assertEqual(plan["comparison_goal"]["observed_resource_dimensions"],{"cpu":[1]})

    def test_distinct_dimensions_count_once_and_oom_only_scope_is_visible(self):
        from cdea_observation_goals import resource_comparison_goals
        from cdea_comparison_inputs import comparison_inputs
        from test_cdea_comparison_inputs import configured
        self.quantitative()
        raw=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
             "Status: Running\nControlled By: ReplicaSet/demo-123\n"
             "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        args={"resource_type":"pods","namespace":"boutique","name":"demo-123"}
        add(self.ledger,"DescribeResource",args,raw)
        add(self.ledger,"DescribeResource",args,raw)
        goals=resource_comparison_goals(self.ledger)
        self.assertEqual(set(goals["demo"]),{"cpu","memory"})
        plan=dependency_plan(self.ledger,self.registry,5)
        self.assertEqual(len(plan["decision"]["branches"]),2)
        self.assertEqual(len(plan["decision"]["nominal_completion"]),2)
        ledger=EvidenceLedger("boutique")
        add(ledger,"DescribeResource",args,raw)
        self.assertEqual(dependency_plan(ledger,self.registry,5)["wire"]["tool"],"GetAppYAML")
        add(ledger,"GetAppYAML",{"app_name":"demo"},configured())
        self.assertIsNone(dependency_plan(ledger,self.registry,5)["wire"])
        row,=comparison_inputs(ledger)["applications"]
        self.assertEqual(row["observed_resource_dimensions"],{"memory":[1]})
        self.assertEqual(row["inputs"][0]["ref"],2)

    def test_normal_path_preserves_existing_offer(self):
        from native_cdea_acquisition import NativeCDEA
        self.quantitative()
        planner=NativeCDEA(self.ledger,SimpleNamespace(remaining=5),self.registry,None,{})
        with patch.object(planner,"_plan",return_value=(("ordinary",[],[]),0)), patch.object(planner,"_dependency_recovery") as execute:
            self.assertIsNone(planner.advance(2))
            execute.assert_not_called()


class ComplementaryArbitrationTests(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        fixture=ProactiveDependencyTests()
        fixture.ledger=self.ledger
        fixture.quantitative()
        self.registry=registry("GetAlerts","GetAppYAML","DescribeResource")

    def test_pure_discovery_only_can_yield_priority(self):
        from native_cdea_acquisition import NativeCDEA
        from cdea_actions import Check
        planner=NativeCDEA(self.ledger,SimpleNamespace(remaining=5),self.registry,None,{})
        args={"namespace":"boutique","resource_type":"deployments","name":"demo"}
        discovery=Check("performance_workload_discovery","DescribeResource",args)
        self.assertTrue(planner.pure_discovery_plan(("discover",[discovery],[1])))
        self.assertIsNotNone(planner.proactive_dependency_plan(("discover",[discovery],[1])))
        self.assertIsNone(planner.proactive_dependency_plan(("unknown",[Check("other","DescribeResource",args)],[1])))
        self.assertIsNone(planner.proactive_dependency_plan(("source",[Check("semantic_comparison_input","DescribeResource",args)],[1])))
        group=frozenset({discovery.signature})
        from dataclasses import replace
        typed=replace(discovery,condition_groups=((group,group,"B"),))
        self.assertIsNone(planner.proactive_dependency_plan(("binding",[typed],[1])))

    def test_fresh_runtime_preempts_pure_discovery_without_extra_read(self):
        from native_cdea_acquisition import NativeCDEA
        from cdea_actions import Check
        planner=NativeCDEA(self.ledger,SimpleNamespace(remaining=5),self.registry,None,{})
        discovery=Check("component_discovery","DescribeResource",
            {"namespace":"boutique","resource_type":"deployments","name":"demo"})
        with patch.object(planner,"_plan",return_value=(("discover",[discovery],[1]),0)), patch.object(
                planner,"_dependency_recovery",return_value={"status":"read"}) as execute:
            self.assertEqual(planner.advance(2),{"status":"read"})
            self.assertTrue(planner.records[-1]["preempted_pure_discovery"])
            self.assertEqual(execute.call_args.kwargs["plan"]["wire"]["tool"],"GetAppYAML")
            self.assertIsNone(planner.advance(2))
            execute.assert_called_once()

    def source_batch(self, *, complete=True, latest_error=False, same_app=True):
        from native_cdea_acquisition import NativeCDEA
        add(self.ledger,"DescribeResource",{"namespace":"boutique","resource_type":"deployments","name":"demo"},
            "Name: demo\nNamespace: boutique\nSelector: app=demo\nReplicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n")
        files=[{"path":"a.py"}]+([] if complete else [{"path":"b.py"}])
        def append(ref,tool,args,raw,error=None):
            self.ledger.append(SimpleNamespace(step_id=ref,action_name=tool,action_input=args,observation=raw,
                  error=error,action_type="tool"))
            return {"status":"read","receipt":self.ledger.entries[-1]}
        first=append(-1,"ListCodeFiles",{"app_name":"demo"},json.dumps({"service":"demo","root":"code/demo","files":files}))
        last=append(-2,"GetSourceCode",{"app_name":"demo" if same_app else "other","file_path":"a.py"},
                    "def example():\n    return 1",error="failed" if latest_error else None)
        planner=NativeCDEA(self.ledger,SimpleNamespace(remaining=5),self.registry,None,{})
        planner.last_native_ref=2
        planner.records=[{"source_step":2,"read":r,"acquisition_scope":"semantic_comparison_input_not_causal_proof"}
                         for r in (first,last)]
        return planner,first

    def test_completed_source_unlocks_same_app_complement_once(self):
        planner,first=self.source_batch()
        with patch.object(planner,"_plan",return_value=(None,0)), patch.object(
                planner,"_dependency_recovery",return_value={"status":"read"}) as execute:
            self.assertEqual(planner.complete_resource_comparison(first,2),{"status":"read"})
            self.assertIsNone(planner.complete_resource_comparison(first,2))
            self.assertEqual(execute.call_args.kwargs["plan"]["wire"]["arguments"],{"app_name":"demo"})
            self.assertEqual(planner.records[-1]["comparison_source_ref"],-2)
            execute.assert_called_once()

    def test_incomplete_failed_and_cross_scope_batches_do_not_continue(self):
        for kw in ({"complete":False},{"latest_error":True},{"same_app":False}):
            with self.subTest(kw=kw):
                self.setUp()
                planner,first=self.source_batch(**kw)
                with patch.object(planner,"_dependency_recovery") as execute:
                    self.assertIsNone(planner.complete_resource_comparison(first,2))
                    execute.assert_not_called()

    def test_completed_source_does_not_override_material_plan(self):
        from cdea_actions import Check
        planner,first=self.source_batch()
        check=Check("semantic_comparison_input","GetAppYAML",{"app_name":"other"})
        with patch.object(planner,"_plan",return_value=(("other source",[check],[1]),0)), patch.object(
                planner,"_dependency_recovery") as execute:
            self.assertIsNone(planner.complete_resource_comparison(first,2))
            execute.assert_not_called()


class ReuseFrontierTests(unittest.TestCase):
    def test_conditional_option_is_visible_without_execution(self):
        from native_cdea_acquisition import NativeCDEA
        ledger=EvidenceLedger("boutique")
        alert(ledger)
        planner=NativeCDEA(ledger,SimpleNamespace(remaining=3),
            registry("GetAlerts","GetAppYAML","GetServiceDependencies"),None,{})
        with patch.object(planner,"_plan",return_value=(None,0)), patch.object(
                planner,"_dependency_recovery") as execute:
            prompt=planner.recovery_frontier()
            data=json.loads(prompt.split("\n")[-1])
            self.assertEqual(data["admitted_options"],[])
            self.assertEqual(data["conditional_comparison_option"]["tool"],"GetAppYAML")
            self.assertEqual(data["conditional_comparison_option"]["arguments"],{"app_name":"demo"})
            self.assertEqual(data["conditional_comparison_option"]["basis_refs"],[1])
            self.assertEqual(planner.tools.remaining,3)
            self.assertEqual(len(ledger.entries),1)
            execute.assert_not_called()

    def test_verified_reuse_exposes_frontier_only_for_exact_receipt(self):
        from native_cdea_acquisition import NativeCDEA
        ledger=EvidenceLedger("boutique")
        args={"namespace":"boutique","service_name":"demo"}
        add(ledger,"GetErrorLogs",args,"Observed error example")
        planner=NativeCDEA(ledger,SimpleNamespace(remaining=2),registry("GetErrorLogs"),None,{})
        source=ledger.entries[-1]
        step=SimpleNamespace(action_type="internal",action_name="ReuseObservation",error=None,
              action_input={"requested_tool":"GetErrorLogs","requested_arguments":args,"source_step":source["step"],
                            "observation_sha256":source["observation_sha256"]})
        with patch.object(planner,"recovery_frontier",return_value="actual frontier") as frontier:
            self.assertEqual(planner.reuse_investigation_context(step),"actual frontier")
            step.action_input["source_step"]=999
            self.assertEqual(planner.reuse_investigation_context(step),"")
            frontier.assert_called_once()


if __name__=="__main__":
    unittest.main()
