"""Metamorphic checks: names, observation removal, rival labels, and isolation.

Synthetic fixtures are intentionally not named after benchmark cases.
This is not evidence of generalization on unseen real incidents.
"""
import ast
import json
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
from pydantic import BaseModel
from evidence_ledger import EvidenceLedger
from asrs_code_defect import code_conditions,oom_source_inquiries
from asrs_performance import performance_conditions
from native_stop_recovery import continuation
from native_semantic_acquisition import semantic_input_choices
from cdea import advice_decision
from test_asrs_performance import PerformanceTest


class AppArgs(BaseModel):
    app_name:str


class SourceArgs(AppArgs):
    file_path:str


class DescribeArgs(BaseModel):
    resource_type:str
    namespace:str
    name:str


def append(ledger,tool,args,raw):
    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name=tool,
        action_input=args,observation=raw,error=None))


def pod_ledger(app,ns,*,reason="OOMKilled",label=None,foreign=False):
    ledger=EvidenceLedger(ns)
    pod=app+"-r9-k2"
    raw=(f"Name: {pod}\nNamespace: {ns if not foreign else 'foreign'}\n"
         f"Labels: app={label or app}\nStatus: Running\nControlled By: ReplicaSet/{app}-r9\n"
         f"Containers:\n  main:\n    Last State: Terminated\n      Reason: {reason}\n")
    append(ledger,"DescribeResource",{"resource_type":"pods","namespace":ns,"name":pod},raw)
    return ledger


class GeneralityTest(unittest.TestCase):
    registry={"ListCodeFiles":SimpleNamespace(args_schema=AppArgs),
              "GetSourceCode":SimpleNamespace(args_schema=SourceArgs),
              "DescribeResource":SimpleNamespace(args_schema=DescribeArgs)}
    gate={"decision":"abstain","terminal_status":"stalled"}

    def test_renaming_preserves_binding_and_actual_acquisition_rank(self):
        for app,ns in (("orchid-api","space-one"),("ledger-worker","space-two"),("m9","ns-7")):
            ledger=pod_ledger(app,ns)
            c,i=code_conditions(ledger,{"root_cause":"code_memory_leak","fault_object":"app/"+app},observable=True)
            self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
            choices=semantic_input_choices([],ledger,self.registry,3,scoped_source_offers=oom_source_inquiries(ledger))
            question,checks,_=choices
            decision=advice_decision(question,checks,3,"cdea")
            chosen=next(c for c in checks if c.signature==decision["selected"])
            self.assertEqual((chosen.tool,chosen.arguments),("ListCodeFiles",{"app_name":app}))
            self.assertFalse(chosen.condition_groups or chosen.decision_groups or chosen.competition_groups)
            append(ledger,"ListCodeFiles",{"app_name":app},json.dumps({"service":app,"root":"code/"+app,
                "files":[{"path":"alpha.py"},{"path":"beta.py"}]}))
            choices=semantic_input_choices([],ledger,self.registry,3,scoped_source_offers=oom_source_inquiries(ledger))
            self.assertEqual({c.arguments["file_path"] for c in choices[1]},{"alpha.py","beta.py"})
            self.assertEqual(semantic_input_choices([],ledger,self.registry,1,scoped_source_offers=oom_source_inquiries(ledger)), choices)

    def test_removed_or_foreign_oom_does_not_trigger(self):
        for kw in ({"reason":"Error"},{"foreign":True}):
            self.assertEqual(oom_source_inquiries(pod_ledger("orchid-api","space-one",**kw)),[])
        ledger=pod_ledger("orchid-api","space-one",label="another-app")
        self.assertEqual(oom_source_inquiries(ledger,"orchid-api"),[])
        ledger=pod_ledger("orchid-api","space-one")
        append(ledger,"DescribeResource",ledger.entries[0]["args"],ledger.steps[0].observation.replace("OOMKilled","Completed"))
        self.assertEqual(oom_source_inquiries(ledger),[])

    def test_same_oom_does_not_choose_a_root_cause(self):
        for cause in ("container_memory_limit_too_low","pod_network_delay","code_memory_leak"):
            from asrs_snapshot import evaluate_snapshot
            ledger=pod_ledger("orchid-api","space-one")
            c,i=evaluate_snapshot(ledger,{"root_cause":cause,"fault_object":"app/orchid-api"},None,{},observable=True)
            offer=continuation([(c,i)],c.identity,ledger,self.registry,self.gate,remaining_tools=4,
                               remaining_models=10,previous_version=None)
            self.assertIsNotNone(offer)
            self.assertIn("observed_source_comparison_input",[g["kind"] for g in offer[1]["reachability"]["groups"]])
            self.assertEqual(c.conditions["M"],"unknown")
            self.assertEqual(c.conditions["L"],"unknown")
            self.assertIsNone(continuation([(c,i)],c.identity,ledger,self.registry,self.gate,
                remaining_tools=4,remaining_models=10,previous_version=offer[0]))

    def cpu_ledger(self,app,ns,positive=True):
        ledger=EvidenceLedger(ns)
        data=PerformanceTest().numeric_sample()
        data["alerts"][0]["name"]=app
        data["alerts"][0]["evidence"]=[s.replace("app-p95",app+"-p95") for s in data["alerts"][0]["evidence"]]
        if not positive:
            data["alerts"][0]["evidence"]=data["alerts"][0]["evidence"][2:]
        append(ledger,"GetAlerts",{},json.dumps(data))
        append(ledger,"GetAppYAML",{"app_name":app},f"kind: Deployment\nmetadata:\n  name: {app}\n  namespace: {ns}\nspec: {{}}\n")
        append(ledger,"ListCodeFiles",{"app_name":app},json.dumps({"service":app,"root":"code/"+app,"files":[{"path":"alpha.py"}]}))
        append(ledger,"GetSourceCode",{"app_name":app,"file_path":"alpha.py"},"def f():\n    return 1\n")
        return ledger

    def test_resource_comparison_independent_of_lead_fault_label(self):
        from asrs_snapshot import evaluate_snapshot
        from comparison_opportunities import comparison_opportunities
        for app,ns in (("orchid-api","space-one"),("ledger-worker","space-two")):
            for positive in (True,False):
                ledger=self.cpu_ledger(app,ns,positive)
                cpu,ci=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/"+app},observable=True)
                for cause in ("pod_network_delay","container_memory_limit_too_low","code_artificial_delay"):
                    lead,li=evaluate_snapshot(ledger,{"root_cause":cause,"fault_object":"app/"+app},None,{},observable=True)
                    evaluated=[(lead,li),(cpu,ci)]
                    opportunities=list(comparison_opportunities(ledger,evaluated,lead.identity))
                    self.assertEqual(bool(opportunities),positive)
                    if positive:
                        self.assertEqual(opportunities[0]["kind"],"same_object_reconsideration")
                        self.assertEqual(opportunities[0]["indication"]["signal_refs"],[1])
                    self.assertEqual(cpu.conditions["M"],"unknown")
                foreign,fi=evaluate_snapshot(ledger,{"root_cause":"pod_network_delay","fault_object":"app/foreign"},None,{},observable=True)
                self.assertEqual(list(comparison_opportunities(ledger,[(foreign,fi),(cpu,ci)],foreign.identity)),[])

    def test_renamed_scopes_use_actual_cdea_dispatch_and_receipt_accounting(self):
        import sys
        from unittest.mock import patch
        from native_cdea_acquisition import NativeCDEA
        from native_treatment import ChargedNativeTools
        # Only the tool's response boundary is synthetic; the planner,
        # action gate, selection, shared budget and receipt logic are real.
        for app,ns in (("worker-red","tenant-a"),("worker-blue","tenant-b")):
            calls=[]
            class Executor:
                def execute(self,tool,args):
                    calls.append((tool,args))
                    if tool=="ListCodeFiles":
                        return {"observation":json.dumps({"service":app,"root":"code/"+app,
                            "files":[{"path":"entry.py"}]}),"error":None}
                    if tool=="GetSourceCode":
                        return {"observation":"def handler():\\n    return 1\\n","error":None}
                    raise AssertionError("Unplanned tool "+tool)
            def record(ledger,tool,args,raw,error):
                ref=min([0]+[e["step"] for e in ledger.entries])-1
                ledger.append(SimpleNamespace(step_id=ref,action_name=tool,action_input=args,
                    observation=raw,error=error))
            ledger=pod_ledger(app,ns)
            tools=ChargedNativeTools(Executor(),2)
            acq=NativeCDEA(ledger,tools,self.registry,None,{})
            with patch.dict(sys.modules,{"shared_gap_loop":SimpleNamespace(append_observation=record)}):
                self.assertEqual(acq.advance(10)["status"],"read")
                self.assertEqual(calls,[("ListCodeFiles",{"app_name":app})])
                self.assertEqual(ledger.entries[-1]["step"],-1)
                self.assertEqual(ledger.entries[-1]["status"],"observed")
                self.assertEqual(tools.remaining,1)
                self.assertIsNone(acq.advance(10))
                self.assertEqual(acq.recover("extended_investigation_without_new_evidence",9)["status"],"read")
                self.assertEqual(calls[-1],("GetSourceCode",{"app_name":app,"file_path":"entry.py"}))
                self.assertEqual(ledger.entries[-1]["step"],-2)
                self.assertEqual(tools.remaining,0)
                self.assertIsNone(acq.recover("extended_investigation_without_new_evidence",8))
                self.assertEqual(len(calls),2)
            self.assertEqual(acq.records[0]["decision"]["verified_slots"],[])
            c,_=code_conditions(ledger,{"root_cause":"code_memory_leak","fault_object":"app/"+app},observable=True)
            self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))

    def test_reuse_of_latest_automatic_comparison_receipt_enables_one_scoped_read(self):
        import sys
        from unittest.mock import patch
        from native_cdea_acquisition import NativeCDEA
        from native_treatment import ChargedNativeTools
        from native_receipt_reuse import NativeReceiptReuse
        for app,ns in (("probe-red","scope-a"),("probe-blue","scope-b")):
            ledger=pod_ledger(app,ns)
            calls=[]
            class Executor:
                def execute(self,tool,args):
                    calls.append((tool,args))
                    assert args["app_name"]==app
                    if tool=="ListCodeFiles":
                        return {"observation":json.dumps({"service":app,"root":"code/"+app,
                            "files":[{"path":"a.py"},{"path":"b.py"}]}),"error":None}
                    assert tool=="GetSourceCode"
                    return {"observation":"def f():\\n    return 1\\n","error":None}
            def record(ledger,tool,args,raw,error):
                ref=min([0]+[e["step"] for e in ledger.entries])-1
                ledger.append(SimpleNamespace(step_id=ref,action_name=tool,action_input=args,
                    observation=raw,error=error))
            tools=ChargedNativeTools(Executor(),3)
            acq=NativeCDEA(ledger,tools,self.registry,None,{})
            reuse=NativeReceiptReuse(tools,ledger,self.registry,None)
            from dataclasses import dataclass
            @dataclass
            class Step:
                step_id:int
                action_type:str
                action_name:str
                action_input:dict
                error:str|None=None
            def inspect(entry,step):
                # Actual reuse wrapper, not a forged reference.
                result=reuse.execute(entry["tool"],entry["args"])
                assert result["error"] is None
                return reuse.after_action(None,Step(step,"tool",entry["tool"],entry["args"]))
            with patch.dict(sys.modules,{"shared_gap_loop":SimpleNamespace(append_observation=record)}):
                self.assertEqual(acq.advance(10)["status"],"read")
                listing=ledger.entries[-1]
                self.assertIsNone(acq.advance_reused_comparison(Step(2,"invalid","ReuseObservation",{}),9))
                step=inspect(listing,2)
                self.assertEqual(acq.advance_reused_comparison(step,9)["status"],"read")
                self.assertEqual(tools.remaining,1)
                self.assertIsNone(acq.advance_reused_comparison(step,9))
                self.assertIsNone(acq.advance_reused_comparison(inspect(listing,3),8))
                source=ledger.entries[-1]
                self.assertEqual(acq.advance_reused_comparison(inspect(source,4),7)["status"],"read")
                self.assertEqual(tools.remaining,0)
                self.assertEqual(len(calls),3)
                self.assertEqual([e["step"] for e in ledger.entries],[1,-1,-2,-3])
                self.assertIsNone(acq.advance_reused_comparison(inspect(ledger.entries[-1],5),6))
            self.assertEqual([r["trigger"] for r in acq.records if r.get("status")=="read" and r.get("trigger")],
                             ["reused_comparison_receipt","reused_comparison_receipt"])
            c,_=code_conditions(ledger,{"root_cause":"code_memory_leak","fault_object":"app/"+app},observable=True)
            self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))

    def test_init_only_oom_is_not_an_application_container_witness(self):
        ledger=pod_ledger("worker-red","tenant-a")
        raw=ledger.steps[0].observation.replace("Containers:", "Init Containers:")
        isolated=EvidenceLedger("tenant-a")
        append(isolated,"DescribeResource",ledger.entries[0]["args"],raw)
        self.assertFalse(oom_source_inquiries(isolated))

    def test_scoped_runtime_modules_have_no_direct_case_or_label_access(self):
        # Narrow regression guard, not a complete information-flow proof.
        from rca_layout import module_files
        sources = module_files()
        for name in ("asrs_code_defect.py","asrs_performance.py","native_stop_recovery.py",
                     "comparison_opportunities.py","native_cdea_acquisition.py","advisor_plan.py"):
            tree=ast.parse(sources[Path(name).stem].read_text())
            for node in ast.walk(tree):
                if isinstance(node,ast.Constant) and isinstance(node.value,str):
                    self.assertIsNone(re.search(r"process-label|tool_cache\.json|(?:codedefect|performance)/\d+|shippingservice|recommendationservice",node.value),name)
                if isinstance(node,ast.Call):
                    self.assertFalse(isinstance(node.func,ast.Name) and node.func.id=="open",name)
                    self.assertFalse(isinstance(node.func,ast.Attribute) and node.func.attr in {"read_text","read_bytes","open"},name)

if __name__=="__main__":
    unittest.main()
