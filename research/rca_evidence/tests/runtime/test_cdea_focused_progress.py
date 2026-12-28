"""Focused CDEA prompt contract; no new action or stop authority."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch
from cdea_focused_progress import render,verify_delivery,MARKER,STALL_MARKER,FRONTIER_MARKER,INSTRUCTION,POLICY


class FocusedCDEAProgressTests(unittest.TestCase):
    def setUp(self):
        self.stall=STALL_MARKER+"Existing comparison has not changed."
        self.acq=SimpleNamespace(recovery_frontier=Mock(return_value=FRONTIER_MARKER+
            'Current material options only.\n{"admitted_options":[],"conditional_comparison_option":null}'))

    def test_only_stalled_question_requests_frontier(self):
        self.assertEqual(render("",self.acq),"")
        self.acq.recovery_frontier.assert_not_called()
        result=render(self.stall,self.acq)
        self.acq.recovery_frontier.assert_called_once_with()
        self.assertIn(FRONTIER_MARKER,result)
        self.assertIn(MARKER+INSTRUCTION,result)
        self.assertIn("neither requires nor prohibits submission",result)
        self.assertIn("Other registered native investigations remain available",result)

    def test_do_not_duplicate_frontier(self):
        self.assertEqual(render(self.stall,self.acq,frontier_already_visible=True),MARKER+INSTRUCTION)
        self.acq.recovery_frontier.assert_not_called()

    def test_verify_exact_delivery_and_no_extra_review_requirement(self):
        good="native prompt"+self.stall+render(self.stall,self.acq)
        normal="native prompt"
        def verify(prompts):
            trace={"steps":[{"prompt":x} for x in prompts]}
            journal=[{"round":1,"prompt":normal},{"round":2,"request_kind":"performance_semantic_shadow"},
                     {"round":3,"prompt":prompts[-1]}]
            return verify_delivery(trace,journal,[],True)
        verify([normal,good])
        for bad in ("native prompt"+self.stall,good.replace(FRONTIER_MARKER,""),
                    good.replace(INSTRUCTION,"changed"),good+MARKER+INSTRUCTION):
            with self.assertRaises(ValueError):
                verify([normal,bad])

    def test_policy_freeze_isolated_and_backwards_compatible(self):
        import native_main_experiment as exp
        with patch.multiple(exp,revision=lambda root:"revision",
                native_source_fingerprint=lambda root:"native",
                research_source_fingerprint=lambda:"research",
                case_fingerprint=lambda root,case:{"case":case}):
            args=dict(cohort_digest=None,model="fixture",temperature=0,qwen=False,
                settings=dict(tools=20,models=20,diagnostic_tokens=4096,review_tokens=16384),seed=1)
            old=exp.make_plan(exp.ROOT,["boutique/performance/1"],**args)
            new=exp.make_plan(exp.ROOT,["boutique/performance/1"],focused_cdea=True,**args)
            self.assertNotIn("focused_cdea",old)
            self.assertNotEqual(old["plan_id"],new["plan_id"])
            self.assertEqual(old["assignments"],new["assignments"])
            self.assertEqual(exp.verify_plan(exp.ROOT,new),new)
            for arm in exp.ARMS:
                self.assertEqual(exp.frozen_cdea_policy(new,exp.FLAGS[arm][0]),
                    POLICY if exp.FLAGS[arm][0] else None)
            with self.assertRaises(ValueError):
                exp.verify_plan(exp.ROOT,new|{"focused_cdea":False})
