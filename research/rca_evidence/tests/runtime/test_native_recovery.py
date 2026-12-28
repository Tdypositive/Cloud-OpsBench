import unittest
import sys
from types import SimpleNamespace
from unittest.mock import patch
from dataclasses import replace
from pydantic import BaseModel
from evidence_ledger import EvidenceLedger
from cdea_actions import Check
from native_cdea_acquisition import NativeCDEA
from native_stop_recovery import reachability,continuation

class Args(BaseModel):
    app_name:str

class RecoveryTest(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("demo")
        self.ledger.append(SimpleNamespace(step_id=1,action_name="GetAlerts",action_input={},
            observation="app1 app2 app3",error=None))
        self.registry={"GetAlerts":SimpleNamespace(args_schema=None),"GetAppYAML":SimpleNamespace(args_schema=Args)}
        self.tools=SimpleNamespace(remaining=4)
        self.candidate=SimpleNamespace(identity="cause@app/app1",scope="snapshot",
            conditions={"B":"supported","M":"unknown","L":"unknown","X":"unknown"})
        self.gate={"decision":"abstain","terminal_status":"stalled"}
    def offer(self,name):
        return {"tool":"GetAppYAML","arguments":{"app_name":name},"basis":1,
                "supports":"A positive mechanism observation","challenges":"The mechanism is not supported"}
    def report(self,info,budget):
        return reachability([(self.candidate,info)],self.candidate.identity,self.ledger,self.registry,self.gate,remaining_tools=budget)
    def test_joint_batch_admission_and_rejection(self):
        info={"advisor_read_batch":[self.offer("app1"),self.offer("app2")]}
        self.assertEqual(self.report(info,0), self.report(info,2))
        self.assertEqual(self.report(info,1)["state"],"reachable")
        self.assertEqual(self.report(info,2)["minimum_tools"],2)
        info["advisor_read_batch"][1]=self.offer("not_observed")
        self.assertEqual(self.report(info,2)["state"],"no_admitted_complete_batch")
    def test_alternative_batches_and_semantic_inputs(self):
        info={"advisor_read_alternatives":[[self.offer("app1"),self.offer("app2")],[self.offer("app3")]],
              "semantic_source_checks":[self.offer("app1"),self.offer("app2")]}
        report=self.report(info,1)
        self.assertEqual(report["minimum_tools"],1)
        self.assertEqual([g["state"] for g in report["groups"]],["reachable"] * 3)
        self.assertNotIn("app3",str(report))
    def test_continuation_exposes_specific_obligation_not_action(self):
        self.candidate.conditions["B"]="unknown"
        info={"validator":"snapshot_code_defect_context",
              "code_source_scope":{"status":"partial_listed_sources_observed","listed_count":3,
                                   "observed_count":1,"listing_refs":[1]},
              "advisor_read_alternatives":[[self.offer("app1")]]}
        version,feedback=continuation([(self.candidate,info)],self.candidate.identity,self.ledger,self.registry,self.gate,
            remaining_tools=4,remaining_models=10,previous_version=None)
        self.assertEqual((version, feedback), continuation([(self.candidate,info)],
            self.candidate.identity,self.ledger,self.registry,self.gate,
            remaining_tools=0,remaining_models=0,previous_version=None))
        self.assertEqual(feedback["proposed_object"],"app/app1")
        self.assertEqual([o["condition"] for o in feedback["evidence_obligations"]],["B","semantic_input"])
        self.assertEqual(feedback["evidence_obligations"][1]["observed_files"],1)
        self.assertTrue(feedback["evidence_obligations"][0]["required_before_semantic_review"])
        self.assertTrue(feedback["evidence_obligations"][1]["requires_verified_object_identity"])
        self.assertIn("completing source inspection alone cannot make the report eligible",feedback["reason"])
        self.assertNotIn("GetAppYAML",str(feedback))
        self.assertIsNone(continuation([(self.candidate,info)],self.candidate.identity,self.ledger,self.registry,self.gate,
            remaining_tools=4,remaining_models=10,previous_version=version))

    def test_semantic_undetermined_allows_only_fresh_context(self):
        from native_stop_recovery import semantic_recovery_checks
        from test_performance_semantic_review import SemanticReviewTest
        from performance_semantic_review import prepare_packet,validate_response
        ledger,c,i=SemanticReviewTest().fixture()
        packet=prepare_packet(ledger,c,i)["packet"]
        response=SemanticReviewTest().answer(packet)
        response["verdict"]="undetermined"
        review=validate_response(packet,response)
        offers=semantic_recovery_checks(ledger,c,i,review)
        self.assertEqual({o["tool"] for o in offers},{"GetErrorLogs","GetRecentLogs"})
        self.assertFalse(semantic_recovery_checks(ledger,c,i,review|{"packet_id":"stale"}))
        self.assertFalse(semantic_recovery_checks(ledger,c,i,review|{"comparative_verdict":"resource_pressure_more_supported"}))
        for n in ("GetErrorLogs","GetRecentLogs"):
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name=n,
                action_input={"namespace":"demo","service_name":"app"},observation="{}",error=None))
        self.assertFalse(semantic_recovery_checks(ledger,c,i,review))
        ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name="GetServiceDependencies",
            action_input={"service_name":"app"},observation="unverified",error=None))
        self.assertFalse(semantic_recovery_checks(ledger,c,i,review))
        self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))

    def test_same_app_cpu_reconsideration_even_without_fresh_tool(self):
        from test_performance_semantic_review import SemanticReviewTest
        from asrs_performance import performance_conditions
        ledger,cpu,info=SemanticReviewTest().fixture()
        network,ni=performance_conditions(ledger,{"root_cause":"pod_network_delay","fault_object":"app/app"},observable=True)
        evaluated=[(network,ni),(cpu,info)]
        version,feedback=continuation(evaluated,network.identity,ledger,{},self.gate,
            remaining_tools=0,remaining_models=3,previous_version=None)
        self.assertEqual(feedback["reachability"]["minimum_tools"],0)
        self.assertTrue(feedback["reachability"]["observed_alternative_indications"])
        self.assertEqual(network.conditions["M"],"unknown")
        self.assertEqual(cpu.conditions["M"],"unknown")
        self.assertIsNone(continuation(evaluated,network.identity,ledger,{},self.gate,
            remaining_tools=0,remaining_models=3,previous_version=version))
        self.assertIsNone(continuation([(network,ni)],network.identity,ledger,{},self.gate,
            remaining_tools=0,remaining_models=3,previous_version=None))

    def test_no_validated_path_not_refutation(self):
        report=self.report({"native_condition_limits":{"M":"no_validated_native_path"}},4)
        self.assertEqual(report["state"],"declared_native_path_limit")
        self.assertEqual(self.candidate.conditions["M"],"unknown")
        self.assertIsNone(continuation([(self.candidate,{})],self.candidate.identity,self.ledger,self.registry,self.gate,
            remaining_tools=4,remaining_models=10,previous_version=None))
    def test_recovery_trigger_is_once_per_evidence_version_and_not_format(self):
        acq=NativeCDEA(self.ledger,self.tools,self.registry,None,{})
        with patch.object(acq,"_acquire",return_value={"status":"read"}) as run:
            self.assertIsNone(acq.recover("repeated_invalid_diagnostic_output",10))
            self.assertEqual(acq.recover("extended_investigation_without_new_evidence",10)["status"],"read")
            self.assertIsNone(acq.recover("repeated_symptom_selection_without_new_evidence",10))
            self.assertEqual(run.call_count,1)
    def test_recovery_does_not_dispatch_untyped_discovery(self):
        acq=NativeCDEA(self.ledger,self.tools,self.registry,None,{})
        c=Check("workload_discovery","GetAppYAML",{"app_name":"app1"},evidence_refs=(1,))
        with patch("native_cdea_acquisition.evaluate_snapshot_candidates",return_value=[]), \
             patch("native_cdea_acquisition.candidate_choices",return_value=("test",[c],[1])), \
             patch("native_semantic_acquisition.prefer_semantic_inputs",return_value=("test",[c],[1])), \
             patch("asrs_code_defect.listed_source_inquiries",return_value=[]), \
             patch("native_cdea_acquisition.execute_planned_read") as read:
            self.assertIsNone(acq.recover("extended_investigation_without_new_evidence",10))
            self.assertEqual(acq.records[-1]["status"],"no_material_recovery_goal")
            read.assert_not_called()
    def test_recovery_dispatches_admitted_typed_goal(self):
        acq=NativeCDEA(self.ledger,self.tools,self.registry,None,{})
        c=Check("validator_read","GetAppYAML",{"app_name":"app1"},evidence_refs=(1,))
        goal=frozenset({c.signature})
        c=replace(c,read_groups=((goal,goal),),condition_groups=((goal,goal,"M"),))
        with patch("native_cdea_acquisition.evaluate_snapshot_candidates",return_value=[]), \
             patch("native_cdea_acquisition.candidate_choices",return_value=("test",[c],[1])), \
             patch("native_semantic_acquisition.prefer_semantic_inputs",return_value=("test",[c],[1])), \
             patch("asrs_code_defect.listed_source_inquiries",return_value=[]), \
             patch.dict(sys.modules,{"shared_gap_loop":SimpleNamespace(append_observation=lambda *a:None)}), \
             patch("native_cdea_acquisition.advice_decision",return_value={"selected":c.signature}), \
             patch("native_cdea_acquisition.execute_planned_read",return_value={"status":"read"}) as read:
            self.assertEqual(acq.recover("extended_investigation_without_new_evidence",10)["status"],"read")
            self.assertEqual(read.call_count,1)
            self.assertEqual(read.call_args.args[2],{"tool":"GetAppYAML","arguments":{"app_name":"app1"}})
            self.assertIsNone(acq.recover("extended_investigation_without_new_evidence",10))

if __name__=="__main__":
    unittest.main()
