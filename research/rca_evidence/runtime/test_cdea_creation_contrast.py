"""CDEA cannot close a creation contrast from a foreign or overlapping witness."""
from copy import deepcopy
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock

from asrs_decision import Candidate, Finding
from cdea_actions import Check
from cdea_creation_contrast import next_stage, project, readmit, finish, local_chain_deltas
import test_asrs_creation_certificate as fixture_module
from asrs_creation_certificate import ACCOUNT


class ScopedCreationContrast(unittest.TestCase):
    def setUp(self):
        fixture=fixture_module.CreationCertificateTest()
        fixture.setUp()
        self.lead=fixture.candidate
        self.info=deepcopy(fixture.info)
        self.info["current_context"]={"configured_account_present_refs":[]}
        self.info["graded_creation_certificate_next_checks"]=[
            dict(tool="DescribeResource",arguments=dict(resource_type="serviceaccount",namespace="demo",name="acct"),basis=2)]
        self.old=Candidate(ACCOUNT+"@app/app","snapshot",fixture.positive,fixture.positive,Finding(),Finding())
        self.other=dict(self.info,validator="snapshot_account")
        self.controller=dict(tool="DescribeResource",
            args=dict(namespace="demo",resource_type="replicasets",name="app-rs"),step=2,status="observed")
        self.ledger=NS(namespace="demo", entries=[dict(step=1,status="observed"),self.controller],
                       evaluated=[(self.lead,self.info),(self.old,self.other)])
        self.engine=NS(ledger=self.ledger,_evaluated_local=lambda:self.ledger.evaluated,registry={},
                       proactive_dependency_plan=Mock(return_value=None))

    def test_older_scope_remains_local_without_capture_confirmation(self):
        stage=next_stage(self.engine,self.controller)
        self.assertEqual(stage[:2],(("creation","demo","app","app-rs"),"account_identity"))
        self.assertEqual(stage[-1],(1,2))
        self.assertIsNone(next_stage(self.engine,{"step":2}))
        projected=project(self.ledger,[{"ref":2}])
        self.assertEqual(projected["older_last_displayed_age_seconds"],[[99,101]])
        self.assertEqual(projected["newer_last_displayed_age_seconds"],[[9,11]])
        self.assertFalse(projected["account_observed_at_capture"])
        self.assertFalse(projected["current_displayed_quota_matches_rejection"])
        self.assertIsNone(project(self.ledger,[{"ref":40}]))

    def test_no_fallback_without_registered_unique_stage(self):
        stage=next_stage(self.engine,self.controller)
        self.assertTrue(stage)
        offer=self.info["graded_creation_certificate_next_checks"][0]
        check=Check("validator_read",offer["tool"],offer["arguments"],evidence_refs=(2,))
        self.assertIsNone(readmit(self.engine,("account",[check],[2]),stage,self.controller))
        self.assertIsNone(readmit(self.engine,("account",[check,check],[2]),stage,self.controller))
        self.assertIsNone(readmit(self.engine,None,stage,self.controller))

    def test_foreign_time_and_conflict_do_not_authorize_scope(self):
        for variant in ("foreign_owner","foreign_receipt_namespace","ambiguous", "overlapping_ages",
                        "missing_age","unexpected_source","partial_display","source_conflict","no_account_offer"):
            with self.subTest(variant=variant):
                self.setUp()
                if variant=="foreign_owner":
                    self.other["competition_scope_key"]=["creation","demo","app","app-rs-old"]
                elif variant=="foreign_receipt_namespace":
                    self.controller["args"]["namespace"]="elsewhere"
                elif variant=="ambiguous":
                    self.ledger.evaluated.append((self.old,self.other))
                elif variant=="overlapping_ages":
                    self.info["recorded_rejections"][0]["last_displayed_age_seconds"]=[10,12]
                elif variant=="missing_age":
                    self.info["recorded_rejections"][0]["last_displayed_age_seconds"]=None
                elif variant=="unexpected_source":
                    self.info["recorded_rejections"][0]["source"]=1
                elif variant=="partial_display":
                    self.controller["status"]="unavailable"
                elif variant=="source_conflict":
                    self.ledger.state={"conflicts":[2]}
                elif variant=="no_account_offer":
                    self.info["graded_creation_certificate_next_checks"]=[]
                self.assertIsNone(next_stage(self.engine,self.controller))
                self.engine._acquire=Mock(side_effect=AssertionError("invalid follow-up"))
                self.engine.last_native_ref=10
                self.engine.records=[]
                self.engine.ledger.semantic_evaluated=[]
                finish(self.engine,dict(status="read",receipt=self.controller),200)
                self.assertFalse(self.engine.records)


    def test_complete_chains_independent_and_entire_basis_visible(self):
        fixture=fixture_module.CreationCertificateTest()
        fixture.setUp()
        fixture.derive()
        info=fixture.info
        self.ledger.entries=[dict(step=i,status="observed") for i in range(1,11)]
        def pair(detail, offset=0):
            local=deepcopy(detail)
            old=deepcopy(detail)
            if offset:
                local["competition_scope_key"]=["creation","demo","other","other-rs"]
                for event in local["recorded_rejections"]:
                    event["source"]+=offset
                local["current_context"]["configured_account_present_refs"]=[3+offset]
                ctx=local["creation_certificate_context"]
                for field in ("account_refs","quota_refs"):
                    ctx[field]=[ref+offset for ref in ctx[field]]
            old=dict(local,validator="snapshot_account")
            positive=Finding(frozenset({1+offset,2+offset}))
            lead=Candidate(fixture.candidate.identity,"snapshot",positive,positive,positive,Finding())
            rival=Candidate(ACCOUNT+"@app/"+local["competition_scope_key"][2],"snapshot",
                            positive,positive,Finding(),Finding())
            return [(lead,local),(rival,old)]

        original=pair(info)
        self.ledger.evaluated=original
        tracked=set()
        rows=[dict(ref=5,status="observed",effect={"outcome":"no_tracked_diagnostic_effect"})]
        self.assertFalse(local_chain_deltas(self.ledger,{1,2,4,5},rows,tracked))
        self.assertFalse(local_chain_deltas(self.ledger,set(range(1,6)),[dict(rows[0],status="unavailable")],tracked))
        self.assertFalse(local_chain_deltas(self.ledger,set(range(1,6)),[dict(rows[0],effect={"outcome":"repeat"})],tracked))
        first,=local_chain_deltas(self.ledger,set(range(1,6)),rows,tracked)
        self.assertEqual(first["proof_refs"],[1,2,3,4,5])
        self.assertEqual(first["new_basis_refs"],[5])
        self.assertFalse(first["stop_or_rank_authority"])
        self.ledger.evaluated=original+pair(info,5)
        self.assertIsNone(project(self.ledger,rows))
        second,=local_chain_deltas(self.ledger,set(range(1,11)),rows+[dict(rows[0],ref=10)],tracked)
        self.assertEqual(second["proof_refs"],[6,7,8,9,10])
        self.assertEqual(second["scope"],("creation","demo","other","other-rs"))
        self.assertFalse(local_chain_deltas(self.ledger,set(range(1,11)),rows,tracked))
        self.assertEqual(len(tracked),2)

if __name__=="__main__":
    unittest.main()
