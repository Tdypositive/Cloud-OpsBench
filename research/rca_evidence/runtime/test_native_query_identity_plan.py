"""Explicit, tamper-evident opt-in; no providers, real inputs or scorer changes."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch,MagicMock
from contextlib import ExitStack
import unittest
import json

import native_main_experiment as exp
from cdea_query_identity import VERSION
from native_treatment import execute

class StopAfterProvenance(Exception):
    pass

class NativeQueryIdentityPlanTests(unittest.TestCase):
    CASE="boutique/fixture/99888891"
    SETTINGS=dict(tools=20,models=20,diagnostic_tokens=4096,review_tokens=16384)
    def setUp(self):
        st=ExitStack();self.addCleanup(st.close)
        tmp=st.enter_context(TemporaryDirectory())
        self.root=Path(tmp)
        protocol=self.root/"protocol.md";protocol.write_text("Synthetic protocol fixture")
        for name,value in (
            ("revision","a"*40),("native_source_fingerprint",{"native":"b"*64}),
            ("research_source_fingerprint",{"runtime":"c"*64}),
            ("case_fingerprint",{"tool_cache.json":"d"*64})):
            st.enter_context(patch.object(exp,name,return_value=value))
        st.enter_context(patch.object(exp,"PROTOCOL",protocol))
    def plan(self,**kw):
        defaults=dict(cohort_digest="e"*64,model="fixture",temperature=0,qwen=False,
                      settings=self.SETTINGS,seed=1214,selected_arms=["native_baseline","native_cdea"],
                      stateful_cdea=True)
        return exp.make_plan(self.root,[self.CASE],**(defaults|kw))
    def test_only_explicit_supported_plan_option_is_frozen(self):
        old=self.plan();new=self.plan(query_identity_version=VERSION)
        self.assertNotIn("query_identity_version",old)
        self.assertEqual(old,self.plan(query_identity_version=None))
        self.assertEqual(new["query_identity_version"],VERSION)
        self.assertNotEqual(old["plan_id"],new["plan_id"])
        self.assertEqual(exp.verify_plan(self.root,new),new)
        self.assertEqual(exp.verify_plan(self.root,old),old)
        self.assertEqual(exp.verify_plan(self.root,self.plan(selected_arms=["native_cdea"],query_identity_version=VERSION))["arms"],["native_cdea"])
    def test_illegal_or_wrong_arm_plans_fail(self):
        for bad in (True,False,0,1,{},[],"",VERSION+"-unknown"):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                self.plan(query_identity_version=bad)
        for flags in (
            dict(stateful_cdea=False),dict(focused_cdea=True),dict(selected_arms=["native_baseline"]),
            dict(selected_arms=exp.ARMS),dict(selected_arms=["native_asrs"]),
            dict(ranked_asrs=True),dict(adaptive_asrs=True),dict(joint_asrs=True),
            dict(bounded_asrs=True),dict(selective_asrs=True)):
            with self.subTest(flags=flags),self.assertRaises(ValueError):
                self.plan(query_identity_version=VERSION,**flags)
    def test_version_field_tampering_is_rejected(self):
        old=self.plan();new=self.plan(query_identity_version=VERSION)
        for original,mutator in (
            (old,lambda x:x.update(query_identity_version=VERSION)),
            (new,lambda x:x.pop("query_identity_version")),
            (new,lambda x:x.update(query_identity_version=True)),
            (new,lambda x:x.update(query_identity_version="unsupported"))):
            damaged=deepcopy(original);mutator(damaged)
            with self.assertRaises(ValueError):exp.verify_plan(self.root,damaged)
        for bad in (None,False,VERSION+"x"):
            # Even rehashing cannot make an unqualified option legal;
            # explicitly null differs from an entirely absent old field.
            damaged={k:v for k,v in old.items() if k!="plan_id"}|dict(query_identity_version=bad)
            damaged["plan_id"]=exp.digest(damaged)
            with self.assertRaises(ValueError):exp.verify_plan(self.root,damaged)
    def test_no_provider_or_treatment_except_assigned_mock(self):
        for plan in (self.plan(),self.plan(query_identity_version=VERSION)):
            for arm in plan["arms"]:
                with self.subTest(arm=arm,version=plan.get("query_identity_version")):
                    sdk=MagicMock();out=self.root/(plan["plan_id"]+arm);out.mkdir()
                    with patch("adapters.model_configuration",return_value=("https://example.invalid/v1","offline")), \
                         patch("native_baseline.execute") as baseline,patch("native_treatment.execute") as treatment, \
                         patch("openai.OpenAI",return_value=sdk) as transport:
                        exp.worker(self.root,plan,self.CASE,arm,out,"https://example.invalid/v1")
                        if arm=="native_baseline":
                            baseline.assert_called_once();treatment.assert_not_called();transport.assert_not_called()
                            self.assertNotIn("query_identity_version",baseline.call_args.kwargs)
                        else:
                            treatment.assert_called_once();baseline.assert_not_called()
                            if "query_identity_version" in plan:
                                self.assertEqual(treatment.call_args.kwargs["query_identity_version"],VERSION)
                            else:self.assertNotIn("query_identity_version",treatment.call_args.kwargs)
                    sdk.chat.completions.create.assert_not_called()
                    marker=exp.read(out/"execution.json")
                    if arm=="native_cdea" and "query_identity_version" in plan:self.assertEqual(marker["query_identity_version"],VERSION)
                    else:self.assertNotIn("query_identity_version",marker)
    def test_direct_treatment_illegal_versions_reject_before_io(self):
        for flags in (
            dict(query_identity_version=True),dict(query_identity_version="unknown"),
            dict(cdea=False,asrs=True),dict(asrs=True),dict(stateful_cdea=False),
            dict(focused_cdea=True),dict(best_effort=True)):
            out=self.root/"never-created"
            args=dict(cdea=True,asrs=False,settings=self.SETTINGS,model="fixture",temperature=0,qwen=False,
                      sdk=MagicMock(),stateful_cdea=True,query_identity_version=VERSION)|flags
            with self.subTest(flags=flags),self.assertRaises(ValueError):
                execute(self.root/"no-source",self.CASE,out,**args)
            self.assertFalse(out.exists())
            args["sdk"].chat.completions.create.assert_not_called()
    def test_result_and_execution_provenance_must_match_before_trace_verification(self):
        for active in (False,True):
            plan=self.plan(**({"query_identity_version":VERSION} if active else {}))
            for arm in plan["arms"]:
                cdea,asrs=exp.FLAGS[arm];path=self.root/(str(active)+arm);path.mkdir()
                exp.write_execution(path,arm,plan,0)
                original_execution=exp.read(path/"execution.json")
                result=dict(case=self.CASE,cdea=cdea,asrs=asrs,fixture=False,
                    settings={k:v for k,v in self.SETTINGS.items() if arm!="native_baseline" or k!="review_tokens"})
                if cdea:result["cdea_policy_version"]=exp.frozen_cdea_policy(plan,cdea)
                if active and arm=="native_cdea":result["query_identity_version"]=VERSION
                original_result=deepcopy(result)
                original_read=exp.read
                def intercepted(p):
                    if p.name=="trace.json":raise StopAfterProvenance()
                    return original_read(p)
                correct=active and arm=="native_cdea"
                for artifact in ("result","execution"):
                    for invalid in (None,False,"unknown",VERSION if not correct else "absent"):
                        e=deepcopy(original_execution);r=deepcopy(original_result)
                        damaged=r if artifact=="result" else e
                        if invalid=="absent":damaged.pop("query_identity_version",None)
                        else:damaged["query_identity_version"]=invalid
                        (path/"result.json").write_text(json.dumps(r));(path/"execution.json").write_text(json.dumps(e))
                        with patch.object(exp,"read",side_effect=intercepted),self.assertRaisesRegex(ValueError,"query identity"):
                            exp.arm_record(path,self.CASE,arm,plan)
                (path/"result.json").write_text(json.dumps(original_result));(path/"execution.json").write_text(json.dumps(original_execution))
                with patch.object(exp,"read",side_effect=intercepted),self.assertRaises(StopAfterProvenance):
                    exp.arm_record(path,self.CASE,arm,plan)

if __name__=="__main__":unittest.main()

