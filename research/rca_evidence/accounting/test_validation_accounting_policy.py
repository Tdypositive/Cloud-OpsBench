"""Public policy fixture only: never read the old ledger, an invoice, or any private trace."""
import copy,json,tempfile,unittest
from pathlib import Path
from branch_ledger import *
from branch_guard import Guard
from test_branch_ledger import H,SRC,P,Q,K,Mem,Endpoint,approve,budget,payload

class OwnerLedgerElection(unittest.TestCase):
    def setUp(self):
        root=Path(__file__).resolve().parents[3]
        home=root/paths(TARGET)
        self.cut=json.loads((home/"opening.json").read_bytes())
        self.act=json.loads((home/"activation.json").read_bytes())
        self.el=self.act["validation_accounting_policy"]
        self.op=digest(self.cut);self.mem=Mem(self.cut)
        self.mem.config[TARGET,paths(TARGET)+"activation.json"]=copy.deepcopy(self.act)
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.api=Endpoint()
    def guard(self,b=TARGET,a=None,run="711"):
        a=a or approve(b);s=self.mem;s.approve(b,a)
        env=dict(GITHUB_REPOSITORY=REPO,GITHUB_REF="refs/heads/"+b,GITHUB_RUN_ATTEMPT="1",GITHUB_RUN_ID=run,GITHUB_ACTOR_ID="150166460")
        return Guard(s,env=env,head=s.head[b],plan=a["plan"],approved_digest=digest(a),checked_out_source=SRC,budget=budget,receipt_dir=self.temp.name,slot_for_index=lambda i:a["slots"][i])
    def call(self,g):return g(self.api.create,endpoint="synthetic",timeout=180,payload=payload)
    def test_elected_amount_is_not_certified(self):
        self.assertIsNone(self.act["validation_cap_qualification"])
        self.assertEqual(validation_basis(self.cut,None,self.el),(self.el["mode"],5683894))
        g=self.guard();self.call(g)
        d=self.mem.docs[TARGET,g.head];self.assertIsNone(d["events"][0]["cap_qualification"])
        f=fold(d,self.cut,TARGET,self.op)
        self.assertFalse(f["historical_bound_certified"]);self.assertEqual(f["validation_accounting_mode"],self.el["mode"])
        self.assertEqual(f["conservative_cap_occupancy"],5683894+17)
        self.assertEqual([e["kind"] for e in d["events"]],["claim","reserve","settle"])
    def test_missing_tampered_ambiguous_or_foreign_authority(self):
        s=self.mem;k=(TARGET,paths(TARGET)+"activation.json")
        for key in self.el:
            bad=copy.deepcopy(self.act);bad["validation_accounting_policy"][key]=None;s.config[k]=bad
            with self.assertRaises(Denied):self.guard()
        for value in ({},None):
            s.config[k]={**self.act,"validation_accounting_policy":value}
            with self.assertRaises(Denied):self.guard()
        s.config[k]={**self.act,"validation_cap_qualification":{"arbitrary":"unverified"}}
        with self.assertRaises(Denied):self.guard()
        s.config[SELECT,paths(SELECT)+"activation.json"]["validation_accounting_policy"]=self.el
        with self.assertRaises(Denied):self.guard(SELECT)
        self.assertEqual((s.n,self.api.calls),(0,0))
    def test_replay_or_changed_opening_cannot_claim(self):
        s=self.mem;k=(TARGET,paths(TARGET)+"opening.json");s.config[k]={**self.cut,"row_count":0}
        with self.assertRaises(Denied):self.guard()
        s.config[k]=self.cut
        old=self.cut["batches"][0]["plan"]
        for a in (approve(TARGET,old),{**approve(TARGET),"study_id":old}):
            with self.assertRaises(Denied):self.guard(a=a)
        self.assertEqual((s.n,self.api.calls),(0,0))
    def test_unknown_response_holds_once_and_retry_refused(self):
        g=self.guard()
        def fail():raise TimeoutError()
        self.api.pre_return=fail
        with self.assertRaises(TimeoutError):self.call(g)
        with self.assertRaises(Denied):self.call(g)
        with self.assertRaises(Denied):self.guard(run="712")
        f=fold(self.mem.docs[TARGET,self.mem.head[TARGET]],self.cut,TARGET,self.op)
        self.assertEqual((self.api.calls,f["open_new"],f["conservative_cap_occupancy"]),(1,RESERVE,5683894+RESERVE))
    def prior_journal(self,debit):
        # 16 verified receipts and one old FULL unresolved reservation in the new journal.
        a=approve(TARGET,Q,slots=[digest(["fixture",i]) for i in range(17)],cap=25_000_000)
        e=[dict(kind="claim",run="710",plan=Q,approval=a,cap_qualification=None,accounting_election=self.el)]
        for j,slot in enumerate(a["slots"]):
            common=dict(index=j,request=slot,run="710",plan=Q)
            e.append(dict(kind="reserve",slot=slot,**common))
            if j!=16:e.append(dict(kind="settle",receipt=digest(["synthetic receipt",j]),debit=RESERVE if j<15 else debit-16*RESERVE,**common))
        doc={**empty(TARGET,self.cut,self.op),"events":e}
        self.assertEqual(fold(doc,self.cut,TARGET,self.op)["new_debit"],debit)
        self.mem.docs[TARGET,H]=doc
    def test_exact_cap_includes_other_batches_and_open_reservations(self):
        self.prior_journal(22_931_082);g=self.guard();self.call(g)
        self.assertEqual(self.api.calls,1)
    def test_one_token_above_cap_no_provider_or_reserve(self):
        self.prior_journal(22_931_083);g=self.guard()
        with self.assertRaises(Denied):self.call(g)
        self.assertEqual((self.api.calls,self.mem.n),(0,1)) # existing claim only
    def test_mismatched_claim_policy_and_batch_limit(self):
        bad=dict(kind="claim",plan=P,run="711",approval=approve(TARGET),cap_qualification=None,accounting_election=None)
        self.mem.approve(TARGET,bad["approval"])
        with self.assertRaises(Denied):transition(self.mem,TARGET,H,bad,self.cut,self.op)
        g=self.guard(a=approve(TARGET,cap=RESERVE-1))
        with self.assertRaises(Denied):self.call(g)
        self.assertEqual(self.api.calls,0)
