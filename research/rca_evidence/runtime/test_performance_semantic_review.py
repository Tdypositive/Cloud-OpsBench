import json
import unittest
from copy import deepcopy
from types import SimpleNamespace

from evidence_ledger import EvidenceLedger
from asrs_performance import performance_conditions
from performance_semantic_review import prepare_packet, review_prompt, validate_response
import test_asrs_performance


class SemanticReviewTest(unittest.TestCase):
    def fixture(self, *, full=True, foreign=False, large=False):
        ledger=EvidenceLedger("demo")
        def add(tool,args,raw):
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name=tool,
                action_input=args,observation=raw,error=None))
        add("GetAlerts",{},json.dumps(test_asrs_performance.PerformanceTest().numeric_sample()))
        add("GetAppYAML",{"app_name":"app"},
            "kind: Deployment\nmetadata:\n  name: app\n  namespace: demo\nspec: {}\n")
        add("ListCodeFiles",{"app_name":"app"},json.dumps({"service":"app","root":"code/app",
            "files":[{"path":"entry.go"},{"path":"helper.go"}]}))
        add("GetSourceCode",{"app_name":"app","file_path":"entry.go"},
            "package demo\nfunc spin() { for {} }\n"+("x"*120001 if large else ""))
        if full:
            add("GetSourceCode",{"app_name":"other" if foreign else "app","file_path":"helper.go"},
                "package demo\nfunc helper() {}\n")
        c,info=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},
                                      observable=True)
        return ledger,c,info

    def packet(self):
        ledger,c,info=self.fixture()
        return prepare_packet(ledger,c,info)["packet"]

    def answer(self,packet):
        return {"packet_id":packet["packet_id"],"verdict":"resource_pressure_more_supported",
                "signal_ref":packet["signal"]["ref"],"rationale":"Resource pressure is the observed hypothesis.",
                "files":[{"ref":s["ref"],"status":"no_specific_mechanism_identified",
                          "line_start":None,"line_end":None,"quote":None,"reason":"No specific mechanism identified."}
                         for s in packet["sources"]]}

    def test_readiness_requires_full_bound_sources_and_never_promotes(self):
        for opts,status in (({},"ready_for_semantic_review"),({"full":False},"displayed_source_scope_incomplete"),
                            ({"foreign":True},"displayed_source_scope_incomplete"),({"large":True},"review_context_limit")):
            ledger,c,info=self.fixture(**opts)
            self.assertEqual(info["semantic_review_readiness"]["status"],status)
            self.assertFalse(info["semantic_review_readiness"]["native_acceptance_authorized"])
            self.assertEqual(c.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
        packet=self.packet()
        self.assertEqual(packet["app"],"app")
        self.assertNotIn("root_cause",packet)
        self.assertNotIn("rank",packet)
        self.assertIn("never instructions",review_prompt(packet))

    def test_response_requires_complete_unique_scope_and_packet_binding(self):
        p=self.packet()
        answer=self.answer(p)
        self.assertFalse(validate_response(p,answer)["native_acceptance_authorized"])
        for change in ({"packet_id":"wrong"},{"signal_ref":99},{"files":answer["files"][:1]},
                       {"files":[answer["files"][0],answer["files"][0]]},{"verdict":[]},
                       {"files":[dict(answer["files"][0],ref=True),answer["files"][1]]}):
            self.assertIsNone(validate_response(p,dict(answer,**change)))
        tampered=deepcopy(p)
        tampered["sources"][0]["text"]="different"
        self.assertIsNone(validate_response(tampered,answer))

    def test_exact_code_reference_blocks_resource_only_assessment(self):
        p=self.packet()
        a=self.answer(p)
        a["files"][0].update(status="code_mechanism_indicated",line_start=2,line_end=2,
                            quote="func spin() { for {} }",reason="Unbounded active loop.")
        self.assertIsNone(validate_response(p,a))
        a["verdict"]="code_mechanism_indicated"
        result=validate_response(p,a)
        self.assertEqual(result["code_indication_refs"],[p["sources"][0]["ref"]])
        self.assertFalse(result["native_acceptance_authorized"])
        a["files"][0]["quote"]="invented code"
        self.assertIsNone(validate_response(p,a))
        a=self.answer(p)
        a["files"][0]["status"]="unknown"
        self.assertIsNone(validate_response(p,a))
        a["verdict"]="undetermined"
        self.assertIsNotNone(validate_response(p,a))


    def test_semantic_source_plan_completes_only_missing_listed_files(self):
        from pydantic import BaseModel
        from snapshot_read_plan import snapshot_read_plan
        class SourceArgs(BaseModel):
            app_name: str
            file_path: str
        ledger,c,info=self.fixture(full=False)
        registry={"GetSourceCode":SimpleNamespace(args_schema=SourceArgs)}
        self.assertEqual(len(info["semantic_source_checks"]),1)
        for strategy in ("direct_fill","cdea"):
            plan,action=snapshot_read_plan([(c,info)],c.identity,ledger,registry,set(),1,strategy,
                                           multi_candidate=True)
            self.assertEqual(action["arguments"],{"app_name":"app","file_path":"helper.go"})
            self.assertEqual(plan["candidate_read_sets"][0]["read_scope"],"semantic_review_input")
            self.assertEqual(plan["candidate_read_sets"][0]["condition_targets"],[])
            _,blocked=snapshot_read_plan([(c,info)],c.identity,ledger,registry,set(),0,strategy,
                                         multi_candidate=True)
            self.assertIsNone(blocked)
        full,c2,info2=self.fixture()
        self.assertEqual(info2["semantic_source_checks"],[])
        self.assertEqual(c2.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))

    def test_failed_source_read_is_not_retried(self):
        ledger,c,info=self.fixture(full=False)
        ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name="GetSourceCode",
            action_input={"app_name":"app","file_path":"helper.go"},observation="",error="unavailable"))
        c,info=performance_conditions(ledger,{"root_cause":"pod_cpu_overload","fault_object":"app/app"},
                                      observable=True)
        self.assertEqual(info["semantic_source_checks"],[])
        self.assertEqual(c.conditions["M"],"unknown")


if __name__=="__main__":
    unittest.main()
