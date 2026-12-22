"""Per-diagnosis cap applies to the external charge boundary, not the Agent or CDEA."""
import unittest
from branch_ledger import *
from test_branch_ledger import Mem,approve,fakecut,H,P,Q

class ArmCap(unittest.TestCase):
    def setUp(self):
        self.cut=fakecut();self.op=digest(self.cut);self.s=Mem(self.cut);self.h=H;self.a=digest("case1/arm1");self.b=digest("case2/arm1");self.c=digest("case1/arm2")
    def claim(self,cap=2_000_000):
        a=approve(TARGET,P,slots=[self.a]*3+[self.b]*2+[self.c]*2,cap=8_000_000,kind="native")
        a["arm_token_cap"]=cap
        self.s.approve(TARGET,a);q=self.s.config[TARGET,paths(TARGET)+"activation.json"]["validation_cap_qualification"]
        self.h=transition(self.s,TARGET,self.h,dict(kind="claim",run="4",plan=P,approval=a,cap_qualification=q),self.cut,self.op)
    def do(self,kind,idx,slot=None,debit=None):
        e=dict(kind=kind,plan=P,run="4",index=idx,request=digest(["synthetic",idx]))
        if kind=="reserve":e["slot"]=slot
        if kind=="settle":e.update(debit=debit,receipt=digest(["verified-receipt",idx]))
        self.h=transition(self.s,TARGET,self.h,e,self.cut,self.op)
    def test_outstanding_hold_uses_full_bound_other_diagnoses_independent(self):
        self.claim();self.do("reserve",0,self.a)
        with self.assertRaisesRegex(Denied,"individual diagnosis"):self.do("reserve",1,self.a)
        self.do("reserve",3,self.b);self.do("reserve",5,self.c)
        self.assertEqual(fold(self.s.docs[TARGET,self.h],self.cut,TARGET,self.op)["open_new"],3*RESERVE)
    def test_settled_614976_plus_reservation_exactly_two_million(self):
        self.claim();self.do("reserve",0,self.a);self.do("settle",0,debit=614976)
        self.do("reserve",1,self.a)
        self.assertEqual(fold(self.s.docs[TARGET,self.h],self.cut,TARGET,self.op)["new_debit"],2_000_000)
    def test_one_more_token_no_reserve_or_cross_charge(self):
        self.claim();self.do("reserve",0,self.a);self.do("settle",0,debit=614977)
        with self.assertRaisesRegex(Denied,"individual diagnosis"):self.do("reserve",1,self.a)
        with self.assertRaises(Denied):self.do("reserve",1,self.b)
        self.do("reserve",3,self.b);self.do("settle",3,debit=19)
        with self.assertRaisesRegex(Denied,"individual diagnosis"):self.do("reserve",2,self.a)
        self.assertEqual(fold(self.s.docs[TARGET,self.h],self.cut,TARGET,self.op)["new_debit"],614996)
    def test_bad_size_prohibited_before_claim(self):
        for v in (None,True,1,1_385_023,8_000_001):
            with self.assertRaises(Denied):self.claim(v)
        self.assertEqual(self.s.n,0)

class OfflineSummary(unittest.TestCase):
    def test_score_filters_text_and_preserves_four_arms(self):
        from branch_official_summary import aggregate
        arms=["native_baseline","native_cdea"];plan={"assignments":[{"case":"case-"+str(i),"arms":arms} for i in range(2)]}
        k=[(r["case"],a) for r in plan["assignments"] for a in arms]
        rows=[dict(case=c,arm=a,status="accept",private_text="never-expose-fixture") for c,a in k[:2]]
        score=[dict(case=c,arm=a,metrics={"JRA":i,"fixture_label":"never-expose-fixture"}) for i,(c,a) in enumerate(k[:2])]
        r={"diagnostics":{"runs":rows},"per_case_metrics":score}
        state=dict(zip(k,["completed","completed","interrupted","unstarted"]))
        p=aggregate(plan,r,state)
        self.assertEqual((p["planned_diagnoses"],p["pairs"]["corrected"],p["pairs"]["incomplete_or_unscored"]),(4,1,1))
        self.assertEqual((p["arms"][arms[0]]["interrupted"],p["arms"][arms[1]]["unstarted"]),(1,1))
        self.assertNotIn("never-expose",str(p))
        with self.assertRaises(ValueError):aggregate(plan,{**r,"per_case_metrics":score+score},state)
    def test_official_failure_never_becomes_zero_jra(self):
        from branch_official_summary import unavailable
        p={"assignments":[{"case":"x","arms":["native_baseline","native_cdea"]}]}
        s=unavailable(p,{("x","native_baseline"):"completed",("x","native_cdea"):"unstarted"})
        self.assertEqual((s["status"],s["planned_diagnoses"],s["completed_unscored"],s["unstarted"]),("score-unavailable",2,1,1))
        self.assertNotIn("official_correct",s)
