"""Synthetic receipt/identity tests; no provider and no historical ledger access."""
import copy,tempfile,unittest
from branch_ledger import *
from branch_guard import Guard
from test_branch_ledger import Mem,fakecut,approve,Endpoint,budget,payload,H,SRC,P

class CleanCap(unittest.TestCase):
    def setUp(self):
        self.cut=fakecut();self.s=Mem(self.cut);self.out=tempfile.TemporaryDirectory();self.addCleanup(self.out.cleanup)
        self.x=digest(["study","case","arm-A"]);self.y=digest(["study","case","arm-B"])
        self.api=Endpoint();self.idx=0
    def attach(self,*,cap=2_000_000,batch=8_000_000,opt=True):
        a=approve(TARGET,P,slots=[self.x,self.x,self.y,self.y],cap=batch,kind="native");a["arm_token_cap"]=cap
        if opt:a["on_clean_arm_cap"]="seal-arm-continue-frozen-order"
        self.s.approve(TARGET,a);env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+TARGET,GITHUB_RUN_ATTEMPT="1",GITHUB_ACTOR_ID="150166460",GITHUB_RUN_ID="857")
        self.g=Guard(self.s,env=env,head=self.s.head[TARGET],plan=P,approved_digest=digest(a),checked_out_source=SRC,budget=budget,receipt_dir=self.out.name,slot_for_index=lambda _:(self.idx,a["slots"][self.idx]))
        return self.g
    def send(self,idx,charge=10):
        self.idx=idx;old=budget.billed_tokens;budget.billed_tokens=lambda _:charge
        try:return self.g(self.api.create,endpoint=budget.ENDPOINT,timeout=180,payload=payload)
        finally:budget.billed_tokens=old
    def test_continue_once_no_second_claim_or_charge_or_reopened_arm(self):
        g=self.attach();self.send(0,614977);h=g.head;count=self.s.n
        z=self.send(1);self.assertIsInstance(z,CleanArmStop);self.assertEqual((self.api.calls,self.s.n,g.head),(1,count,h))
        self.send(2);self.assertEqual(self.api.calls,2)
        with self.assertRaisesRegex(Denied,"already externally capped"):self.send(1)
        self.assertTrue(g.poisoned);self.assertEqual(self.api.calls,2)
        rows=self.s.docs[TARGET,g.head]["events"];self.assertEqual([e["kind"] for e in rows],["claim","reserve","settle","reserve","settle"]);self.assertEqual([e["index"] for e in rows if e["kind"]=="reserve"],[0,2])
    def test_exact_cap_dispatches(self):
        self.attach();self.send(0,614976);self.send(1);self.assertEqual(self.api.calls,2)
    def test_batch_priority_over_censor(self):
        self.attach(batch=2_000_000);self.send(0,614977)
        with self.assertRaisesRegex(Denied,"batch or branch cap"):self.send(1)
        self.assertTrue(self.g.poisoned);self.assertEqual((self.api.calls,len(self.g.retired_slots)),(1,0))
    def test_global_priority_over_censor(self):
        self.s.config[TARGET,paths(TARGET)+"activation.json"]["validation_cap_qualification"]["upper"]=28_000_000
        self.attach();self.send(0,614977)
        with self.assertRaisesRegex(Denied,"batch or branch cap"):self.send(1)
        self.assertTrue(self.g.poisoned);self.assertEqual((self.api.calls,len(self.g.retired_slots)),(1,0))
    def test_other_open_or_racing_head_stops_whole_batch(self):
        self.attach();self.send(0,614977);self.s.move_other_file(TARGET)
        with self.assertRaisesRegex(Denied,"uncertain journal"):self.send(1)
        self.assertEqual((self.api.calls,len(self.g.retired_slots)),(1,0));self.assertTrue(self.g.poisoned)
    def test_unknown_old_new_reserve_denies_even_clean_arm_overrun(self):
        g=self.attach();g.head=transition(self.s,TARGET,g.head,dict(kind="reserve",plan=P,run="857",index=2,slot=self.y,request=digest("uncertain elsewhere")),self.cut,digest(self.cut))
        self.send(0,614977)
        with self.assertRaisesRegex(Denied,"uncertain journal"):self.send(1)
        self.assertEqual((self.api.calls,len(g.retired_slots)),(1,0));self.assertTrue(g.poisoned)
    def test_ambiguous_reserve_never_becomes_clean_censor(self):
        g=self.attach();initial=self.s.commit
        def fail(b,h,path,doc):
            initial(b,h,path,doc)
            raise TimeoutError("unknown accepted CAS")
        self.s.commit=fail
        with self.assertRaises(TimeoutError):self.send(0)
        with self.assertRaises(Denied):self.send(2)
        self.assertEqual((self.api.calls,len(g.retired_slots)),(0,0));self.assertTrue(g.poisoned)
        self.assertEqual(fold(self.s.docs[TARGET,self.s.head[TARGET]],self.cut,TARGET,digest(self.cut))["open_new"],RESERVE)
    def test_timeout_and_bad_receipt_still_fatal(self):
        self.attach()
        with self.assertRaises(Denied):self.send(0,0)
        with self.assertRaises(Denied):self.send(2)
        self.assertEqual((self.api.calls,len(self.g.retired_slots)),(1,0));self.assertTrue(self.g.poisoned)
    def test_old_batch_does_not_inherit_new_policy(self):
        self.attach(opt=False);self.send(0,614977)
        with self.assertRaisesRegex(Denied,"individual diagnosis"):self.send(1)
        self.assertTrue(self.g.poisoned);self.assertFalse(self.g.retired_slots)

    def test_after_conflicting_settlement_repair_only_no_more_dispatch(self):
        self.attach();self.api.pre_return=lambda:self.s.move_other_file(TARGET)
        with self.assertRaisesRegex(Denied,"settlement needed reconciliation"):self.send(0,19)
        with self.assertRaises(Denied):self.send(2)
        self.assertEqual((self.api.calls,len(self.g.retired_slots)),(1,0))
        balance=fold(self.s.docs[TARGET,self.s.head[TARGET]],self.cut,TARGET,digest(self.cut))
        self.assertEqual((balance["new_debit"],balance["open_new"]),(19,0))
    def test_accepted_settlement_ack_loss_deduplicates_then_stops(self):
        self.attach();commit=self.s.commit
        def accept_then_timeout(b,h,path,doc):
            new=commit(b,h,path,doc)
            if doc["events"][-1]["kind"]=="settle":raise TimeoutError("dropped acknowledgement")
            return new
        self.s.commit=accept_then_timeout
        with self.assertRaisesRegex(Denied,"settlement needed reconciliation"):self.send(0,17)
        with self.assertRaises(Denied):self.send(2)
        rows=self.s.docs[TARGET,self.s.head[TARGET]]["events"]
        self.assertEqual([v["kind"] for v in rows],["claim","reserve","settle"])
        self.assertEqual(self.api.calls,1)
