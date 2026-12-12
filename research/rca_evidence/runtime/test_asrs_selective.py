"""Offline checks of selective review on actual validator outputs."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

import asrs_selective as policy
from asrs_draft_score import review_loss_bucket, review_loss_summary
from asrs_semantic_stop import assess_semantic_stop
from asrs_snapshot import evaluate_snapshot
from asrs_bounded import graded_decide
from code_semantic_review import validate_response
import test_code_semantic_review as code
import test_evidence_progress as source
import test_asrs_source_only_stop as empty


class Selective(unittest.TestCase):
    def setUp(self):
        f=code.CodeReviewTest()
        f.setUp()
        f.positive_effect()
        self.ledger=f.ledger
        self.c,self.info=evaluate_snapshot(f.ledger,f.proposal,None,{},observable=True)
        self.p=f.evaluated()[2]["packet"]
        self.response=f.response(self.p)
        self.gate=graded_decide([(self.c,self.info)],proposed=self.c.identity,format_valid=True,
                                remaining_tools=3,remaining_models=2,observable=True)
        self.review=dict(policy.code_response(self.p,self.response),prompt_policy=policy.PROMPT,
                         model_calls=1,request_round=6)
        self.draft=dict(top_3_predictions=[dict(f.proposal,rank=1)])
        self.event=dict(draft=self.draft,lead_candidate=f.proposal,asrs_decision=self.gate,
                        asrs_policy="observable_sufficient",decision="abstain")

    def assess(self,gate=None,review=None,fresh=True,selected=None,selective=True):
        return assess_semantic_stop(self.ledger,self.c,self.info,gate or self.gate,
            {"selected":selected},review or self.review,draft_fresh=fresh,remaining_models=0,selective=selective)

    def test_positive_independent_comparison_needs_no_second_call(self):
        self.assertEqual(self.assess()["required_next_action"],policy.REUSE)
        self.assertNotEqual(self.assess(selective=False)["required_next_action"],policy.REUSE)
        self.assertFalse(policy.direct(self.gate))

    def test_refusals_and_failed_receipts_do_not_qualify(self):
        for edit in (dict(status="semantic_review_incomplete_response"),dict(packet_id="stale"),
                dict(effect_ref=None),dict(selected_cause="code_artificial_delay"),dict(reused=True),
                dict(model_calls=0),dict(unknown_source_count=1),dict(code_indications=[]),
                dict(request_round=None),dict(comparative_verdict="undetermined")):
            self.assertNotEqual(self.assess(review=self.review|edit)["required_next_action"],policy.REUSE)
        self.assertNotEqual(self.assess(fresh=False)["required_next_action"],policy.REUSE)
        self.assertNotEqual(self.assess(selected="pending")["required_next_action"],policy.REUSE)

    def test_competition_conflict_and_pending_checks(self):
        from asrs_decision import Candidate, Finding
        ref=Finding(positive=frozenset({1}))
        effect=Finding(positive=frozenset({2}))
        c=Candidate(self.c.identity,"snapshot",ref,effect,effect,Finding())
        info={"validator":"snapshot_service","competition_scope_key":("service","scope")}
        def decide(report):
            return graded_decide([(c,info)],proposed=c.identity,format_valid=True,
                remaining_tools=0,remaining_models=0,observable=True,competition=report)
        pending={"rivals":[{"state":"unknown_current_read_available","candidate":"alternative"}]}
        self.assertFalse(policy.direct(decide(pending)))
        local=decide(None)
        self.assertEqual(local["conditions"][c.identity]["X"],"unknown")
        self.assertTrue(policy.direct(local))
        for edit in (dict(material_rivals=["rival"]),dict(conflicting_candidates=["conflict"]),
                     dict(blocked_by="budget"),dict(next_action={"tool":"read"}),
                     dict(observable_competition={"pending_discriminative_reads":["rival"]})):
            self.assertFalse(policy.direct(local|edit))
            self.assertNotEqual(self.assess(gate=self.gate|edit)["required_next_action"],policy.REUSE)
        self.assertFalse(policy.direct(local|dict(local_bml_candidates=["a","b"])))

    def test_optional_negative_reason_only(self):
        for empty_reason in ("",None):
            response=deepcopy(self.response)
            row=next(x for x in response["files"] if x["status"]=="no_specific_mechanism")
            row["reason"]=empty_reason
            snapshot=deepcopy(response)
            self.assertIsNone(validate_response(self.p,response))
            self.assertIsNotNone(policy.code_response(self.p,response))
            self.assertEqual(response,snapshot)
            for edit in (dict(effect_quote="fake"),dict(packet_id="old"),dict(files=response["files"][:-1])):
                self.assertIsNone(policy.code_response(self.p,response|edit))
            row["status"]="unknown"
            self.assertIsNone(policy.code_response(self.p,response))
            row["status"]="no_specific_mechanism"
            next(x for x in response["files"] if x["status"]=="mechanism_indicated")["reason"]=empty_reason
            self.assertIsNone(policy.code_response(self.p,response))

    def test_source_only_defers_without_validated_incident_path(self):
        f=empty.TerminalSourceAssessmentTests()
        f.setUp()
        gate=f.gate|dict(material_rivals=[],conflicting_candidates=[])
        self.assertFalse(policy.source_review_needed(f.ledger,f.c,f.i,gate,f.plan,"Timeout",5))
        fx=source.MultiMechanism()
        fx.setUp()
        f=fx.fx
        self.assertTrue(policy.source_review_needed(f.ledger,f.c,f.i,gate,f.plan,"Timeout",2))
        self.assertFalse(policy.source_review_needed(f.ledger,f.c,f.i,gate,f.plan,"Timeout",1))
        for p in (self.p,f.packet):
            self.assertEqual(json.loads(policy.code_prompt(p).rsplit("\n",1)[-1]),p)
        self.assertIn("undetermined",policy.code_prompt(f.packet))

    def test_review_loss_is_separate_and_does_not_recover_stale_predictions(self):
        failure=dict(self.event,decision="format_incomplete",review_execution_failure={"status":"invalid"})
        result=dict(status="format_incomplete",predictions=[])
        self.assertEqual(review_loss_bucket(result,[failure],lambda p:True),"review_failed_correct")
        self.assertEqual(review_loss_bucket(result,[failure,dict(failure,lead_candidate={})],lambda p:True),
                         "unbound_draft")
        self.assertEqual(review_loss_summary({"review_failed_correct":2,"accept_correct":1,
                          "abstain_incorrect":1})["correct_lead_loss_rate"],2/3)
        self.assertFalse(result["predictions"])

    def test_frozen_selective_option_isolated_from_historical_arms(self):
        import native_main_experiment as exp
        with patch.multiple(exp,revision=lambda root:"rev",native_source_fingerprint=lambda root:"native",
                research_source_fingerprint=lambda:"research",case_fingerprint=lambda root,case:{"case":case}):
            args=dict(cohort_digest=None,model="fixture",temperature=0,qwen=False,seed=1,
                settings=dict(tools=20,models=20,diagnostic_tokens=4096,review_tokens=16384))
            cases=["boutique/performance/1"]
            old=exp.make_plan(exp.ROOT,cases,**args)
            new=exp.make_plan(exp.ROOT,cases,selective_asrs=True,**args)
            self.assertNotIn("selective_asrs",old)
            self.assertEqual(exp.verify_plan(exp.ROOT,new),new)
            self.assertEqual(old["assignments"],new["assignments"])
            self.assertEqual(exp.frozen_asrs_policy(new,True),policy.POLICY)
            self.assertIsNone(exp.frozen_asrs_policy(new,False))
            with self.assertRaises(ValueError):
                exp.make_plan(exp.ROOT,cases,selective_asrs=True,selected_arms=["native_cdea"],**args)
            with self.assertRaises(ValueError):
                exp.verify_plan(exp.ROOT,new|{"selective_asrs":False})
