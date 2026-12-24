"""Synthetic controls for an optional inquiry; no real data, score or model provider."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import json
import unittest
from unittest.mock import MagicMock, patch

from cdea_typed_source_inquiry import reading, _scopes, opportunities, VERSION
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
import native_main_experiment as experiment
import test_native_query_identity_plan as identity_fixture

APP="paymentservice"
W="2030-11-13 02:00:00 ~ 2030-11-13 02:03:00"
W2=W.replace("02:","03:")
LINE="FILESYSTEM_WRITE_SURGE [fs_write_bytes] | Normal=0B/s -> Current=480B/s (New Spike) | Peak=500B/s"

def raw(rows):
    return json.dumps({"status":"has_anomalies","alerts":rows,"alert_count":len(rows)})

def row(window=W,lines=(LINE,),app=APP):
    return dict(name=app,type="Service",status="ABNORMAL",time_range=window,evidence=list(lines))

def add(ledger,tool,args,raw,error=None):
    ledger.append(NS(step_id=len(ledger.entries)+1,action_name=tool,
                     action_input=args,observation=raw,error=error))

class TypedSourceTests(unittest.TestCase):
    def test_exact_percent_not_context_rounded_and_typed_display(self):
        self.assertIsNotNone(reading(LINE))
        self.assertIsNotNone(reading(LINE.replace("Normal=0B","Normal=4B").replace("New Spike","+11900%")))
        for a,b in [("Current=480","Current=501"),("New Spike","+100%"),("0B/s","0ms"),
                    ("Current=480","Current=4.8e2"),("New Spike","+4..2%")]:
            self.assertIsNone(reading(LINE.replace(a,b)))
        false_round="FILESYSTEM_WRITE_SURGE [fs_write_bytes] | Normal=484850582344252.637672745322B/s -> Current=489581683065412.300834691279B/s (+0.975785302409%) | Peak=489581683065412.300834691279B/s"
        self.assertIsNone(reading(false_round))
    def test_same_window_bad_metric_quarantines_only_that_window(self):
        for bad in (LINE.replace("480","-1"),LINE.replace("480","4800"),LINE.replace("New Spike","+1..%"),
                    LINE.replace("480","220"),"BAD [fs_write_bytes] | current=no_value"):
            self.assertEqual(_scopes(raw([row(lines=[LINE,bad]),row(W2)]),APP),
                             [dict(app=APP,dimension="fs_write_bytes",window=W2)])
        self.assertEqual(len(_scopes(raw([row(),row(lines=[LINE.replace("480","480.00")])]),APP)),1)
        self.assertEqual(_scopes(raw([row(app="frontend")]),APP),[])

    def test_same_time_different_text_never_votes_or_escapes_conflicts(self):
        alt=W.replace(" 02:", " 2:")
        self.assertEqual(_scopes(raw([row(),row(alt)]),APP),[dict(app=APP,dimension="fs_write_bytes",window=W)])
        self.assertEqual(_scopes(raw([row(),row(alt,[LINE.replace("480","360")])]),APP),[])
    def test_incomplete_receipt_only_withholds_new_option(self):
        for entry in ({"step":1},{"tool":"GetAlerts"},{"tool":"GetAlerts","args":None}):
            pl=NS(namespace="boutique",entries=[entry])
            self.assertEqual(opportunities(pl,{"GetSourceCode":1,"ListCodeFiles":1},"boutique"),[])

    def test_visibility_priority_origin_and_no_reopen(self):
        import sys
        src=Path(__file__).resolve().parents[3]/"agents/cloudops_skill_agent"
        with patch.object(sys,"path",[str(src),*sys.path]),TemporaryDirectory() as tmp:
            from tools.cloudops import create_k8s_tools,build_tool_registry
            (Path(tmp)/"tool_cache.json").write_text("{}")
            registry=build_tool_registry(create_k8s_tools(tmp,"boutique","performance"))
            ledger=OnlineLedger("boutique")
            pl=NativeCDEA(ledger,NS(remaining=20),registry,None,{},typed_source_system="boutique")
            many=[row(W.replace("02:",f"{h:02d}:")) for h in range(11)]
            add(ledger,"GetAlerts",{},raw(many))
            args=dict(resource_type="deployments",name=APP,namespace="boutique")
            add(ledger,"DescribeResource",args, f"Name: {APP}\nNamespace: boutique\nSelector: app={APP}\nReplicas: 3 desired | 3 updated | 3 total | 3 available | 0 unavailable\n")
            snapshot=deepcopy(ledger.state["V"])
            self.assertEqual(pl.typed_source_options(visible_refs={1}),[])
            self.assertEqual(pl.typed_source_options(visible_refs={2}),[])
            self.assertFalse(pl.shown_typed_source_apps)
            opts=pl.typed_source_options(visible_refs={1,2})
            self.assertEqual(len(opts),1)
            self.assertEqual(len(opts[0]["effect_scopes"]),2)
            self.assertEqual(opts[0]["additional_clean_windows_omitted"],9)
            self.assertEqual(opportunities(ledger,registry,"boutique",shown={APP}),[])
            self.assertEqual(opts[0]["basis_refs"],[1,2]);self.assertEqual(opts[0]["arguments"],{"app_name":APP})
            self.assertEqual(pl.typed_source_options(),opts)
            with patch.object(pl,"material_frontier",return_value={"admitted_options":[{"tool":"Other"}],"conditional_comparison_option":None}):
                self.assertEqual(pl.typed_source_options(),[])
            self.assertEqual(ledger.state["V"],snapshot)
            self.assertFalse(pl.shown_typed_source_apps)
            for name in ("ListCodeFiles","GetSourceCode"):
                self.assertFalse(opportunities(ledger,{k:v for k,v in registry.items() if k!=name},"boutique"))
            self.assertFalse(opportunities(ledger,registry,"train-ticket"))
            self.assertFalse(opportunities(ledger,registry,"unregistered"))
            # Synthetic same names and real registered code tools still cannot
            # add an app outside the platform-provided inventory.
            from tools.snapshot import SYSTEM_CONFIG
            alternate={"default_namespace":"boutique","app_services":["unrelated"]}
            with patch.dict(SYSTEM_CONFIG,{"unit":alternate}):
                self.assertFalse(opportunities(ledger,registry,"unit"))
            # A real attempted direct read (without List) must not reopen a listing.
            add(ledger,"GetSourceCode",dict(app_name=APP,file_path="main.py"),"not available","not available")
            self.assertEqual(pl.typed_source_options(),[])

class NativeVersionContract(unittest.TestCase):
    # Use the existing synthetic plan fixture, never fingerprint a real case.
    CASE=identity_fixture.NativeQueryIdentityPlanTests.CASE
    SETTINGS=identity_fixture.NativeQueryIdentityPlanTests.SETTINGS
    setUp=identity_fixture.NativeQueryIdentityPlanTests.setUp
    plan=identity_fixture.NativeQueryIdentityPlanTests.plan
    def test_default_off_independent_versions_and_tamper(self):
        from cdea_query_identity import VERSION as ID
        old=self.plan(); typed=self.plan(typed_source_version=VERSION)
        both=self.plan(typed_source_version=VERSION,query_identity_version=ID)
        self.assertNotIn("typed_source_version",old)
        self.assertNotIn("query_identity_version",typed)
        self.assertEqual(old,self.plan(typed_source_version=None))
        self.assertEqual(experiment.verify_plan(self.root,both),both)
        self.assertEqual(len({x["plan_id"] for x in (old,typed,both)}),3)
        for arm in typed["arms"]:
            self.assertEqual(experiment.frozen_typed_source(typed,arm),VERSION if arm=="native_cdea" else None)
            self.assertIsNone(experiment.frozen_query_identity(typed,arm))
        for field in (None,"bad",False):
            tampered=deepcopy(typed);tampered["typed_source_version"]=field
            with self.assertRaises(ValueError):experiment.verify_plan(self.root,tampered)
    def test_illegal_arms_or_modes(self):
        for bad in (True,{},VERSION+"-unknown"):
            with self.assertRaises(ValueError):self.plan(typed_source_version=bad)
        for flags in (dict(selected_arms=["native_baseline"]),dict(selected_arms=experiment.ARMS),
                      dict(stateful_cdea=False),dict(ranked_asrs=True),dict(focused_cdea=True)):
            with self.assertRaises(ValueError):self.plan(typed_source_version=VERSION,**flags)
        from native_treatment import execute
        for flags in (dict(cdea=False),dict(asrs=True),dict(stateful_cdea=False),dict(best_effort=True)):
            out=self.root/"not-created";args=dict(cdea=True,asrs=False,settings=self.SETTINGS,model="fixture",
                temperature=0,qwen=False,sdk=MagicMock(),stateful_cdea=True,typed_source_version=VERSION)|flags
            with self.assertRaises(ValueError):execute(self.root,self.CASE,out,**args)
            self.assertFalse(out.exists())
    def test_worker_flag_not_passed_to_original_and_records_are_pinned(self):
        for active in (False,True):
            plan=self.plan(**({"typed_source_version":VERSION} if active else {}))
            for arm in plan["arms"]:
                out=self.root/(str(active)+arm);out.mkdir()
                sdk=MagicMock()
                with patch("adapters.model_configuration",return_value=("https://example.invalid/v1","offline")), \
                     patch("native_baseline.execute") as base,patch("native_treatment.execute") as treatment, \
                     patch("openai.OpenAI",return_value=sdk) as transport:
                    experiment.worker(self.root,plan,self.CASE,arm,out,"https://example.invalid/v1")
                chosen=base if arm=="native_baseline" else treatment
                chosen.assert_called_once()
                expected=active and arm=="native_cdea"
                self.assertEqual("typed_source_version" in chosen.call_args.kwargs,expected)
                marker=experiment.read(out/"execution.json")
                self.assertEqual("typed_source_version" in marker,expected)
                if expected:
                    self.assertEqual(chosen.call_args.kwargs["typed_source_version"],VERSION)
                    self.assertEqual(marker["typed_source_version"],VERSION)
                if arm=="native_baseline":
                    treatment.assert_not_called();transport.assert_not_called()
                sdk.chat.completions.create.assert_not_called()
                cdea,asrs=experiment.FLAGS[arm]
                result={"case":self.CASE,"cdea":cdea,"asrs":asrs,"fixture":False,
                        "settings":{k:v for k,v in self.SETTINGS.items() if cdea or k!="review_tokens"}}
                if cdea:result["cdea_policy_version"]=experiment.frozen_cdea_policy(plan,cdea)
                if expected:result["typed_source_version"]=VERSION
                for name,original in (("result",result),("execution",marker)):
                    for altered in (None,False,"wrong", "absent" if expected else VERSION):
                        values={"result":dict(result),"execution":dict(marker)}
                        if altered=="absent": values[name].pop("typed_source_version")
                        else: values[name]["typed_source_version"]=altered
                        for key,v in values.items():(out/(key+".json")).write_text(json.dumps(v))
                        with self.assertRaisesRegex(ValueError,"typed source inquiry"):
                            experiment.arm_record(out,self.CASE,arm,plan)
