"""Narrow controls for a visible same-app identity prerequisite; no model."""
import json
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from pydantic import BaseModel

from asrs_code_defect import app_binding
from cdea_bound_source_identity import complete_visible_source_identity
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import listing, manifest


class AppArgs(BaseModel):
    app_name: str


class BoundSourceIdentityTest(unittest.TestCase):
    def append(self, ref, tool, args, text, error=None):
        self.ledger.append(NS(step_id=ref, action_name=tool, action_input=args,
                              observation=text, error=error))

    def setUp(self):
        self.ledger = EvidenceLedger("boutique")
        self.summary = json.dumps(dict(total_log_count=5, total_errors=1, patterns=[
            dict(count=1, sample='{"level":"ERROR","message":"synthetic controlled runtime error"}')]))
        self.append(1, "GetErrorLogs", dict(namespace="boutique", service_name="demo"), self.summary)
        self.append(2, "ListCodeFiles", dict(app_name="demo"), listing())
        self.append(-1, "GetSourceCode", dict(app_name="demo", file_path="main.go"), "package demo")
        self.append(-2, "GetSourceCode", dict(app_name="demo", file_path="helper.go"), "package demo")
        self.registry = {"GetAppYAML": NS(args_schema=AppArgs)}
        self.log = []
        self.reply = manifest()
        self.error = None
        self.prior_plan = None
        self.old_effect_paths = []
        self.fresh = [{"acquisition_scope":"semantic_comparison_input_not_causal_proof",
                       "read":{"receipt":self.ledger.entries[-1]}}]
        self.cdea = NS(ledger=self.ledger, registry=self.registry, last_native_ref=2,
                       records=list(self.fresh), _plan=lambda:(self.prior_plan,0), _acquire=self.acquire)
        self.visible = {1,2,-1,-2}

    def acquire(self, record, models, *, recovery, effect_context_offers):
        self.assertFalse(recovery)
        self.assertEqual(models, 8)
        offer, = effect_context_offers
        o, = offer
        self.assertEqual(o["tool"], "GetAppYAML")
        self.assertEqual(o["arguments"], {"app_name":"demo"})
        self.log.append(o)
        self.append(-20-len(self.log),"GetAppYAML",{"app_name":"demo"},self.reply,self.error)
        return {"status":"read","receipt":self.ledger.entries[-1]}

    def run_one(self):
        with patch("cdea_bound_source_identity.scoped_effect_inquiries", return_value=self.old_effect_paths):
            complete_visible_source_identity(self.cdea, fresh_records=self.fresh,
                visible_refs=self.visible, request_step=3, remaining_models=8)

    def check_no_dispatch(self):
        self.run_one()
        self.assertEqual(self.log, [])
        self.assertFalse(any(r.get("trigger")=="visible_complete_source_missing_object_identity" for r in self.cdea.records))

    def test_identity_dispatch_does_not_seed_later_cdea_placement(self):
        from native_cdea_acquisition import NativeCDEA
        acquisition=NativeCDEA(self.ledger,NS(remaining=8),self.registry,None,{})
        args={"tool":"GetAppYAML","arguments":{"app_name":"demo"}}
        received={"status":"read","receipt":{"step":-20,"tool":"GetAppYAML"}}
        loop = NS(append_observation=lambda *a, **kw: self.fail("stub read must not append"))
        with patch.dict(sys.modules,{"shared_gap_loop":loop}), \
             patch("native_cdea_acquisition.execute_planned_read",return_value=received), \
             patch.object(acquisition,"_open_placement_prerequisite") as placement:
            private={"allow_placement_continuation":False}
            self.assertEqual(acquisition._dispatch(private,8,args),received)
            placement.assert_not_called()
            normal={}
            self.assertEqual(acquisition._dispatch(normal,8,args),received)
            placement.assert_called_once_with(received,normal)

    def test_native_identity_progress_bound_to_new_manifest_only(self):
        self.assertEqual(app_binding(self.ledger,"demo")[0].verdict.value, "unknown")
        self.run_one()
        self.assertEqual(len(self.log),1)
        r = self.cdea.records[-1]
        self.assertEqual(r["request_step"],3)
        self.assertIs(r["allow_placement_continuation"],False)
        self.assertEqual(r["visible_source_identity"]["outcome"], "receipt_bound_identity")
        self.assertEqual(r["visible_source_identity"]["identity_ref"], -21)
        self.assertEqual(app_binding(self.ledger,"demo")[0].verdict.value, "supported")
        self.run_one()
        self.assertEqual(len(self.log),1)

    def test_existing_same_window_native_plan_has_priority(self):
        self.prior_plan=("independent higher-priority selector", [], [])
        self.check_no_dispatch()

    def test_old_optional_priority_has_priority_even_when_not_dispatched(self):
        self.old_effect_paths=[[{"tool":"GetAlerts"}]]
        with patch.object(self.cdea,"_plan",side_effect=AssertionError("priority was not preserved")):
            self.check_no_dispatch()

    def test_recent_source_without_exact_current_record_does_not_count(self):
        self.fresh=[]
        self.check_no_dispatch()

    def test_each_missing_visible_input_vetoes(self):
        for ref in (1,2,-1,-2):
            with self.subTest(ref=ref):
                self.visible={1,2,-1,-2}-{ref}
                self.check_no_dispatch()

    def test_unregistered_manifest_vetoes(self):
        self.registry.clear()
        self.check_no_dispatch()

    def test_earlier_failed_manifest_never_retried(self):
        entries=list(self.ledger.steps)
        self.ledger=EvidenceLedger("boutique")
        self.cdea.ledger=self.ledger
        for t in entries[:-1]: self.ledger.append(t)
        self.append(-5,"GetAppYAML",{"app_name":"demo"},None,"synthetic earlier failure")
        self.ledger.append(entries[-1])
        self.check_no_dispatch()

    def test_foreign_logs_do_not_supply_same_scope_effect(self):
        entries=list(self.ledger.steps)[1:]
        self.ledger=EvidenceLedger("boutique")
        self.cdea.ledger=self.ledger
        self.append(1,"GetErrorLogs",dict(namespace="boutique",service_name="foreign"),self.summary)
        for t in entries:self.ledger.append(t)
        self.check_no_dispatch()

    def test_incomplete_actual_source_batch_does_not_trigger(self):
        self.ledger=EvidenceLedger("boutique")
        self.cdea.ledger=self.ledger
        self.append(1,"GetErrorLogs",dict(namespace="boutique",service_name="demo"),self.summary)
        self.append(2,"ListCodeFiles",dict(app_name="demo"),listing())
        self.append(-1,"GetSourceCode",dict(app_name="demo",file_path="main.go"),"package demo")
        self.fresh=[{"acquisition_scope":"semantic_comparison_input_not_causal_proof",
                     "read":{"receipt":self.ledger.entries[-1]}}]
        self.check_no_dispatch()

    def test_already_completed_duplicate_cannot_create_new_trigger(self):
        self.append(-3,"GetSourceCode",dict(app_name="demo",file_path="helper.go"),"package demo")
        self.fresh=[{"acquisition_scope":"semantic_comparison_input_not_causal_proof",
                     "read":{"receipt":self.ledger.entries[-1]}}]
        self.visible.add(-3)
        self.check_no_dispatch()

    def test_all_validator_candidates_must_agree(self):
        from asrs_code_defect import code_conditions
        seen=[]
        def dissent(*a,**kw):
            c, info=code_conditions(*a,**kw)
            seen.append(c)
            if len(seen)>1: info=dict(info,next_checks=[])
            return c,info
        with patch("cdea_bound_source_identity.code_conditions",side_effect=dissent):
            self.check_no_dispatch()
        self.assertEqual(len(seen),2)

    def test_conflicting_identity_blocks_without_a_manifest_attempt(self):
        steps=list(self.ledger.steps)
        self.ledger=EvidenceLedger("boutique")
        self.cdea.ledger=self.ledger
        for t in steps[:-1]:
            self.ledger.append(t)
        args=dict(namespace="boutique",resource_type="deployments",name="demo")
        self.append(-4,"DescribeResource",args,"Name: demo\nNamespace: boutique\nSelector: app=demo\n")
        self.append(-5,"DescribeResource",args,"Name: demo\nNamespace: boutique\nSelector: app=different\n")
        self.ledger.append(steps[-1])
        self.visible.update((-4,-5))
        self.assertEqual(app_binding(self.ledger,"demo")[0].verdict.value,"conflict")
        self.check_no_dispatch()

    def test_manifest_failure_and_foreign_return_never_get_credit_or_a_followon(self):
        for reply,error in ((None,"synthetic failure"),(manifest(name="foreign"),None),
                            ("Error: YAML configuration not recorded.",None)):
            with self.subTest(reply_present=reply is not None):
                self.setUp()
                self.reply,self.error=reply,error
                self.run_one()
                self.assertEqual(len(self.log),1)
                r=self.cdea.records[-1]["visible_source_identity"]
                self.assertEqual(r["outcome"],"no_identity_effect_established")
                self.assertIsNone(r["identity_ref"])
                self.assertEqual(app_binding(self.ledger,"demo")[0].verdict.value,"unknown")
                self.run_one()
                self.assertEqual(len(self.log),1)


if __name__ == "__main__":
    unittest.main()
