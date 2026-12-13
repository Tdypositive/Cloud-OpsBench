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
        self.assertIsNotNone(semantic_input_choices([],ledger,registry,0,scoped_source_offers=[[offer]]))
        add(ledger,"GetErrorLogs",offer["arguments"],"unavailable",error="failed")
        self.assertEqual(incident_log_offers(ledger),[])
        self.assertEqual(incident_log_offers(self.incident(False)),[])

    def test_conflicting_or_unrelated_topology_does_not_open_log(self):
        ledger=self.incident()
        add(ledger,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── unrelated"))
        self.assertEqual(incident_log_offers(ledger),[])

class PlacementQuestionTests(unittest.TestCase):
    def setUp(self):
        self.ledger=network_ledger()
        class ResourceArgs(BaseModel):
            namespace:str
            resource_type:str
            output_wide:bool=False
            show_labels:bool=False
            name:str=""
        self.registry={"GetResources":SimpleNamespace(args_schema=ResourceArgs)}
        self.wide={"namespace":"boutique","resource_type":"pods","output_wide":True}
        self.labels={"namespace":"boutique","resource_type":"pods","show_labels":True}
        self.wide_raw=("NAME READY STATUS RESTARTS AGE IP NODE NOMINATED NODE READINESS GATES\n"
                      "arbitrary-pod 1/1 Running 0 5m 10.0.0.1 host-y <none> <none>\n")
        self.label_raw=("NAME READY STATUS RESTARTS AGE LABELS\n"
                       "arbitrary-pod 1/1 Running 0 5m app=demo,other=x\n")

    def test_missing_two_input_batch_budget_and_dynamic_update(self):
        from cdea_diagnostic_goals import placement_offers,placement_context,diagnostic_question_plan,diagnostic_questions
        self.assertEqual(len(placement_offers(self.ledger)),2)
        self.assertEqual(diagnostic_question_plan(self.ledger,self.registry,1,None),
                         diagnostic_question_plan(self.ledger,self.registry,2,None))
        goal,plan=diagnostic_question_plan(self.ledger,self.registry,2,None)
        self.assertEqual(goal,"network_scope_placement")
        group=frozenset(c.signature for c in plan[1])
        self.assertEqual(len(group),2)
        self.assertTrue(all(c.read_groups==((group,group),) for c in plan[1]))
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        offer,=placement_offers(self.ledger)
        self.assertEqual(offer["arguments"],self.labels)
        self.assertEqual(placement_context(self.ledger)["app_nodes"],{})
        self.assertIsNotNone(diagnostic_question_plan(self.ledger,self.registry,1,None))
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        self.assertEqual(placement_context(self.ledger)["app_nodes"],{"app/demo":["node/host-y"]})
        self.assertEqual(placement_offers(self.ledger),[])
        self.assertEqual(diagnostic_questions(self.ledger)[0]["placement_status"],"displayed_placement_available")
        self.assertIn("not_service_routing",placement_context(self.ledger)["scope"])

    def test_no_guess_from_pod_name_or_retry_failed_channel(self):
        from cdea_diagnostic_goals import placement_offers,placement_context
        add(self.ledger,"GetResources",self.wide,self.wide_raw.replace("arbitrary-pod","demo-abc"))
        self.assertEqual(placement_context(self.ledger)["app_nodes"],{})
        add(self.ledger,"GetResources",self.labels,"unavailable",error="failed")
        self.assertEqual(placement_offers(self.ledger),[])

    def test_conflicting_pod_placement_not_credited(self):
        from cdea_diagnostic_goals import placement_context,placement_offers
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        add(self.ledger,"GetResources",self.wide,self.wide_raw.replace("host-y","host-z"))
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        self.assertEqual(placement_context(self.ledger)["conflicting_pod_count"],1)
        self.assertEqual(placement_context(self.ledger)["app_nodes"],{})
        self.assertEqual(placement_offers(self.ledger),[])

    def test_preserve_explicit_mechanism_or_competition_obligations(self):
        from cdea_actions import Check
        from cdea_diagnostic_goals import diagnostic_question_plan
        key=frozenset({"test"})
        for checks in ([Check("validator_read","DescribeResource",{},condition_groups=((key,key,"M"),))],
                       [Check("validator_read","DescribeResource",{},competition_groups=((key,key,("a","b")),))]):
            self.assertIsNone(diagnostic_question_plan(self.ledger,self.registry,2,("existing",checks,[1])))

class NativeQuestionExecutionTests(unittest.TestCase):
    """Run actual _acquire and execute_planned_read with charged fake returns."""
    setUp=PlacementQuestionTests.setUp

    def executor(self,fail_first=False):
        from native_cdea_acquisition import NativeCDEA
        class Tools:
            calls=0
            reused={}
            rejected={}
            remaining=2
        tools=Tools()
        calls=[]
        def execute(tool,args):
            calls.append((tool,args))
            tools.calls+=1
            tools.remaining-=1
            if fail_first and tools.calls==1:
                return {"observation":"Error: unavailable","error":"failed"}
            return {"observation":self.label_raw if args.get("show_labels") else self.wide_raw,"error":None}
        tools.execute=execute
        self.registry["GetAlerts"]=SimpleNamespace(args_schema=None)
        return NativeCDEA(self.ledger,tools,self.registry,None,{}),calls

    def run_acquisition(self,acq):
        import sys
        from unittest.mock import patch
        def append(ledger,tool,args,raw,error):
            ledger.append(SimpleNamespace(step_id=-len(ledger.entries),action_name=tool,
                                          action_input=args,observation=raw,error=error))
        with patch("native_cdea_acquisition.evaluate_snapshot_candidates",return_value=[]), \
             patch("native_cdea_acquisition.candidate_choices",return_value=None), \
             patch.dict(sys.modules,{"shared_gap_loop":SimpleNamespace(append_observation=append)}):
            return acq.advance(1)

    def test_actual_two_input_group_completed_before_next_model(self):
        from cdea_diagnostic_goals import placement_context
        acq,calls=self.executor()
        read=self.run_acquisition(acq)
        self.assertEqual(read["status"],"read")
        self.assertEqual(acq.tools.calls,2)
        self.assertEqual(len(calls),2)
        self.assertEqual(placement_context(self.ledger)["app_nodes"],{"app/demo":["node/host-y"]})
        self.assertEqual(acq.records[-1]["trigger"],"diagnostic_question_batch_continuation")
        self.assertEqual(acq.records[-1]["selected_basis"]["declared_tests"],[])
        self.assertEqual(len(self.ledger.entries),3)

    def test_failed_first_read_does_not_continue_or_retry(self):
        acq,calls=self.executor(fail_first=True)
        self.assertEqual(self.run_acquisition(acq)["status"],"read")
        self.assertEqual(len(calls),1)
        self.assertEqual(self.ledger.entries[-1]["status"],"error")
        self.assertIsNone(self.run_acquisition(acq))

    def test_actual_topology_opens_association_before_next_model(self):
        from native_cdea_acquisition import NativeCDEA
        import sys
        from unittest.mock import patch
        ledger=DiagnosticGoalsTests().incident(False)
        class DependencyArgs(BaseModel):
            service_name:str
        class LogArgs(DependencyArgs):
            namespace:str
        registry={"GetServiceDependencies":SimpleNamespace(args_schema=DependencyArgs),
                  "GetErrorLogs":SimpleNamespace(args_schema=LogArgs),
                  "GetAlerts":SimpleNamespace(args_schema=None)}
        calls=[]
        tools=SimpleNamespace(remaining=2,calls=0,reused={},rejected={})
        def execute(tool,args):
            calls.append(tool)
            tools.calls+=1
            tools.remaining-=1
            return {"observation":tree("entry","└── demo") if tool=="GetServiceDependencies" else "Request error: downstream operation failed","error":None}
        def append(ledger,tool,args,raw,error):
            ledger.append(SimpleNamespace(step_id=-len(ledger.entries),action_name=tool,
                                          action_input=args,observation=raw,error=error))
        tools.execute=execute
        acq=NativeCDEA(ledger,tools,registry,None,{})
        with patch("native_cdea_acquisition.evaluate_snapshot_candidates",return_value=[]), \
             patch("native_cdea_acquisition.candidate_choices",return_value=None), \
             patch.dict(sys.modules,{"shared_gap_loop":SimpleNamespace(append_observation=append)}):
            read=acq.complete_effect_context(1)
        self.assertEqual(read["status"],"read")
        self.assertEqual(calls,["GetServiceDependencies","GetErrorLogs"])
        self.assertEqual(acq.records[-1]["trigger"],"observed_dependency_opens_association")
        self.assertEqual(acq.records[-1]["selected_basis"]["declared_tests"],[])

class QuestionRankingTests(unittest.TestCase):
    def test_scope_priority_distinct_coverage_cost_and_tie(self):
        from cdea_diagnostic_goals import rank_question_batches
        rows=[{"rank":rank,"signature":(key,)} for key,rank in
              [("z",(0,5,-1)),("b",(1,2,-2)),("a",(1,2,-2)),
               ("c",(1,2,-1)),("d",(1,1,-1))]]
        self.assertEqual([r["signature"][0] for r in rank_question_batches(rows)],["c","a","b","d","z"])

    def test_association_plan_retains_alert_and_actual_path_references(self):
        from cdea_diagnostic_goals import question_batches,rank_question_batches
        ledger=DiagnosticGoalsTests().incident()
        class LogArgs(BaseModel):
            namespace:str
            service_name:str
        registry={"GetErrorLogs":SimpleNamespace(args_schema=LogArgs)}
        batch,=rank_question_batches(question_batches(ledger,registry,1))
        self.assertEqual(batch["rank"],(0,1))
        self.assertEqual(batch["plan"][1][0].evidence_refs,(5,6))
        self.assertEqual(batch["plan"][2],[5,6])
        # Duplicate path receipts do not increase the number of distinct
        # question comparisons or the required tool reads.
        add(ledger,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── demo"))
        duplicate,=question_batches(ledger,registry,1)
        self.assertEqual(duplicate["rank"],batch["rank"])

class NetworkObservabilityTests(unittest.TestCase):
    setUp=PlacementQuestionTests.setUp

    def assessment(self,registry=None,budget=2):
        from cdea_diagnostic_goals import diagnostic_questions
        return diagnostic_questions(self.ledger,self.registry if registry is None else registry,budget)[0]["observability"]

    def test_registry_budget_and_missing_context_are_distinct(self):
        from cdea_diagnostic_goals import diagnostic_question_prompt
        full=self.assessment()
        self.assertEqual(full["placement_acquisition"],"admissible_missing_context")
        self.assertEqual(self.assessment(budget=1),self.assessment(budget=10))
        self.assertEqual(self.assessment({})["placement_acquisition"],"no_admissible_registered_context_path")
        self.assertEqual(set(full["direct_discriminators"].values()),{"no_validated_acquisition_path"})
        unknown=self.assessment({**self.registry,"UnmodeledNetworkProbe":SimpleNamespace(args_schema=None)})
        self.assertEqual(unknown["unmodeled_registered_tools"],["UnmodeledNetworkProbe"])
        self.assertEqual(unknown["scope"],"validated_planner_capability_not_proof_of_absence")
        self.assertIn("not evidence against a hypothesis",diagnostic_question_prompt(self.ledger,self.registry,2))

    def test_completed_placement_does_not_resolve_mechanism_or_localize_fault(self):
        add(self.ledger,"GetResources",self.wide,self.wide_raw)
        add(self.ledger,"GetResources",self.labels,self.label_raw)
        state=self.assessment(budget=0)
        self.assertEqual(state["placement_acquisition"],"observed_context_not_fault_localization")
        self.assertEqual(state["mechanism_resolution"],"not_identified_by_current_validated_channels")
        self.assertEqual(state["scope_resolution"],"placement_and_retransmission_do_not_localize_fault")
        self.assertEqual(set(state["direct_discriminators"].values()),{"no_validated_acquisition_path"})

    def test_failed_context_is_not_missing_retry_or_exclusion(self):
        add(self.ledger,"GetResources",self.labels,"unavailable",error="failed")
        state=self.assessment()
        self.assertEqual(state["placement_acquisition"],"no_current_novel_context_path")
        self.assertEqual(set(state["direct_discriminators"].values()),{"no_validated_acquisition_path"})

    def test_stall_recovery_rejects_generic_channel_expansion_but_keeps_independent_oom(self):
        from cdea_dependency_plan import dependency_plan
        from cdea_diagnostic_goals import network_only_scopes
        from test_cdea_dependency_plan import registry
        reg=registry("GetAlerts","GetAppYAML","DescribeResource","GetServiceDependencies","GetErrorLogs","GetRecentLogs")
        self.assertEqual(network_only_scopes(self.ledger),{"demo"})
        self.assertIsNone(dependency_plan(self.ledger,reg,5)["wire"])
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        self.assertIsNone(dependency_plan(self.ledger,reg,5)["wire"])
        self.assertEqual(dependency_plan(self.ledger,reg,5)["deferred_network_only_scopes"],["demo"])
        pod=("Name: demo-123\nNamespace: boutique\nLabels: app=demo\n"
             "Status: Running\nControlled By: ReplicaSet/demo-123\n"
             "Containers:\n  main:\n    Last State: Terminated\n      Reason: OOMKilled\n")
        add(self.ledger,"DescribeResource",{"resource_type":"pods","namespace":"boutique","name":"demo-123"},pod)
        self.assertEqual(network_only_scopes(self.ledger),set())
        self.assertEqual(dependency_plan(self.ledger,reg,5)["wire"],
                         {"tool":"GetAppYAML","arguments":{"app_name":"demo"}})

    def test_independent_cpu_signal_remains_admitted_under_network_coobservation(self):
        from cdea_dependency_plan import dependency_plan
        from cdea_diagnostic_goals import network_only_scopes
        from test_cdea_dependency_plan import registry
        raw=json.loads(self.ledger.raw(1))
        raw["alerts"][1]["evidence"]+=["RESOURCE_SATURATION [cpu_cfs] | Val: 0.923s (Throttled)",
            "RESOURCE_SATURATION [cpu core] | Normal=0.03 cores -> Current=0.15 cores (+400.0%)"]
        ledger=EvidenceLedger("boutique")
        add(ledger,"GetAlerts",{},json.dumps(raw))
        self.assertEqual(network_only_scopes(ledger),set())
        plan=dependency_plan(ledger,registry("GetAppYAML"),5,proactive=True)
        self.assertEqual(plan["wire"],{"tool":"GetAppYAML","arguments":{"app_name":"demo"}})
        self.assertEqual(plan["comparison_goal"]["observed_resource_dimensions"],{"cpu":[1]})

class RequestEntryPriorityTests(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        add(self.ledger,"GetAlerts",{},alert("gateway-x"))
        class LogArgs(BaseModel):
            namespace:str
            service_name:str
        self.registry={"GetErrorLogs":SimpleNamespace(args_schema=LogArgs),
                       "GetAlerts":SimpleNamespace(args_schema=None)}

    def test_positive_request_entry_opens_log_without_source_or_topology(self):
        from cdea_diagnostic_goals import diagnostic_question_plan,diagnostic_questions
        from cdea_actions import Check
        discovery=("ordinary discovery",[Check("service_workload_discovery","DescribeResource",{})],[1])
        goal,plan=diagnostic_question_plan(self.ledger,self.registry,1,discovery)
        self.assertEqual(goal,"request_entry_error_context")
        c,=plan[1]
        self.assertEqual(c.tool,"GetErrorLogs")
        self.assertEqual(c.arguments,{"namespace":"boutique","service_name":"gateway-x"})
        self.assertEqual(c.evidence_refs,(1,))
        self.assertFalse(c.condition_groups or c.decision_groups or c.competition_groups)
        q,=diagnostic_questions(self.ledger)
        self.assertEqual(q["scope"],"observed_impact_entry_not_fault_object")
        self.assertEqual(q["log_input_status"],"missing")

    def test_no_retry_after_error_or_observed_return(self):
        from cdea_diagnostic_goals import diagnostic_question_plan,diagnostic_questions
        self.assertIsNone(diagnostic_question_plan(self.ledger,{},10,None))
        self.assertIsNotNone(diagnostic_question_plan(self.ledger,self.registry,0,None))
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"gateway-x"},"unavailable",error="failed")
        self.assertIsNone(diagnostic_question_plan(self.ledger,self.registry,10,None))
        self.assertEqual(diagnostic_questions(self.ledger)[0]["log_input_status"],"attempted_unavailable")

    def test_conflicting_envelope_and_non_request_symptoms_do_not_open_entry(self):
        from cdea_diagnostic_goals import early_request_log_offers
        add(self.ledger,"GetAlerts",{},alert("different"))
        self.assertEqual(early_request_log_offers(self.ledger),[])
        self.assertEqual(early_request_log_offers(network_ledger()),[])

    def test_material_declared_obligation_preserved(self):
        from cdea_diagnostic_goals import diagnostic_question_plan
        from cdea_actions import Check
        g=frozenset({"g"})
        material=("typed test",[Check("validator_read","DescribeResource",{},
                   condition_groups=((g,g,"M"),))],[1])
        self.assertIsNone(diagnostic_question_plan(self.ledger,self.registry,2,material))

    def test_duplicate_rows_do_not_inflate_priority(self):
        from cdea_diagnostic_goals import question_batches,request_entry_questions
        data=json.loads(alert("gateway-x"))
        data["alerts"]*=3
        data["alert_count"]=3
        ledger=EvidenceLedger("boutique")
        add(ledger,"GetAlerts",{},json.dumps(data))
        q,=request_entry_questions(ledger)
        self.assertEqual(q["distinct_request_operations"],1)
        b,=question_batches(ledger,self.registry,1)
        self.assertEqual(b["rank"],(2,1))

    def test_native_acquire_executes_entry_log_before_next_model(self):
        import sys
        from unittest.mock import patch
        from native_cdea_acquisition import NativeCDEA
        calls=[]
        tools=SimpleNamespace(remaining=2,calls=0,reused={},rejected={})
        def execute(tool,args):
            calls.append((tool,args))
            tools.calls+=1
            tools.remaining-=1
            return {"observation":"Observed entry request error","error":None}
        def append(ledger,tool,args,raw,error):
            ledger.append(SimpleNamespace(step_id=-len(ledger.entries),action_name=tool,
                          action_input=args,observation=raw,error=error))
        tools.execute=execute
        acq=NativeCDEA(self.ledger,tools,self.registry,None,{})
        with patch("native_cdea_acquisition.evaluate_snapshot_candidates",return_value=[]), \
             patch("native_cdea_acquisition.candidate_choices",return_value=None), \
             patch.dict(sys.modules,{"shared_gap_loop":SimpleNamespace(append_observation=append)}):
            result=acq.advance(1)
        self.assertEqual(result["status"],"read")
        self.assertEqual(calls,[("GetErrorLogs",{"namespace":"boutique","service_name":"gateway-x"})])
        self.assertEqual(acq.records[-1]["selected_basis"]["diagnostic_question"],
                         "CDEA diagnostic question: request_entry_error_context")
        self.assertEqual(acq.records[-1]["selected_basis"]["declared_tests"],[])
