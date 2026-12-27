"""The original baseline must stay intact for every plan outside the v3/v3 comparison."""
from contextlib import ExitStack
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import native_main_experiment as n
from quiet_native79_score import request_id


class SummaryPair(TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for k in ("case_fingerprint","research_source_fingerprint","native_source_fingerprint","revision"):
            stack.enter_context(patch.object(n,k,return_value="test"))
        self.base = dict(cohort_digest="test", model="qwen3.8-flash",temperature=0,qwen=False,
                         settings=dict(tools=40,models=40,diagnostic_tokens=4096,review_tokens=16384),
                         selected_arms=n.ARMS[:2],evidence_guidance=True,address_guidance=True,seed=1006)

    def plan(self, **options):
        return n.make_plan(n.ROOT,["boutique/example/1"], **(self.base | options))

    def test_baseline_is_unchanged_by_default(self):
        p = self.plan()
        self.assertEqual(p, self.plan(state_summary_pair=False))
        self.assertEqual(n.arm_flags(p,n.ARMS[0]),(False,False))
        self.assertNotIn("state_summary_pair",p)
        n.verify_plan(n.ROOT,p)

    def test_both_use_v3_only_b_gets_summary(self):
        p = self.plan(state_summary_pair=True)
        n.verify_plan(n.ROOT,p)
        for i,arm in enumerate(n.ARMS[:2]):
            self.assertEqual(n.arm_flags(p,arm),(True,False))
            self.assertEqual(p["arm_flags"][arm],dict(cdea=True,asrs=False,state_summary=bool(i)))
        self.assertEqual(*[request_id("1","id",0,"slot",p,"prompt",arm) for arm in n.ARMS[:2]])
        for flag in ("cdea","asrs","state_summary"):
            altered = deepcopy(p)
            altered["arm_flags"][n.ARMS[0]][flag] ^= True
            with self.assertRaises(ValueError):
                n.verify_plan(n.ROOT,altered)

    def test_invalid_regimes(self):
        for change in (dict(selected_arms=n.ARMS),dict(selected_arms=[n.ARMS[1]]),
                       dict(shared_output_protocol=False),dict(address_guidance=False),
                       dict(ranked_asrs=True),dict(state_summary_pair=1)):
            with self.assertRaises(ValueError):
                self.plan(**(dict(state_summary_pair=True) | change))


class Statistics(TestCase):
    def test_uncertainty(self):
        from aggregate_state_online import paired
        self.assertEqual(paired([1,0,0,0])["leave_one_out"],[0,1/3])
        self.assertEqual(paired([1,1,1,1])["exact_p"],0.125)
        self.assertEqual(paired([1,-1,0,0])["exact_p"],1)
        self.assertIsNone(paired([])["difference"])

    def test_planned_does_not_drop_failures(self):
        from aggregate_state_online import calculate, A, B
        rows = [dict(case="boutique/family/"+str(i),arm=a,status="incomplete")
                for i in range(4) for a in (A,B)]
        self.assertEqual(calculate(dict(rows=rows))["planned"]["n"],4)
        self.assertEqual(calculate(dict(rows=rows))["submitted"]["n"],0)
        with self.assertRaises(ValueError):
            calculate(dict(rows=rows[:-1]))
