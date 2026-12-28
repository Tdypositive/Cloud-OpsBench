import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace as NS
from unittest.mock import patch
from continue_blind import continue_unstarted, digest, dump, base, budget, USED, HELD
from reconcile_blind import ORIGIN, PREFIX


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.bank = [(digest(str(i)),str(i)) for i in range(45)]
        self.plan = digest(dump([k for k,_ in self.bank]))
        self.replies = [dict(prompt_sha256=k,usage=self.usage(10000)) for k,_ in self.bank[:8]]
        previous = dict(identity=dict(run=ORIGIN,plan=self.plan),
                        arms=[dict(state="complete" if i<7 else "active",pair=[k,"blind_snapshot_comparison"])
                              for i,(k,_) in enumerate(self.bank[:8])],
                        rows=[dict(arm=i,charge=10000 if i<7 else HELD,settled=i<7) for i in range(8)])
        self.replies[6]["usage"] = self.usage(USED-60000)
        previous["rows"][6]["charge"] = USED-60000
        prior = dict(identity=dict(plan="unrelated"),rows=[dict(charge=base.PRIOR)])
        self.store = NS(sha=PREFIX,doc=dict(limit=30_000_000,batches=[prior,previous]),commit=lambda:None)
        self.sent = []

    def usage(self,amount):
        return dict(prompt_tokens=amount-1,completion_tokens=1,total_tokens=amount,
                    completion_tokens_details=dict(reasoning_tokens=0))

    def exercise(self):
        def send(**kwargs):
            self.sent.append(kwargs["messages"][0]["content"])
            return NS(model=budget.MODEL,id=str(len(self.sent)),choices=[],usage=NS(model_dump=lambda:self.usage(20000)))
        with patch.object(base,"PLAN",self.plan), redirect_stdout(StringIO()):
            return continue_unstarted(self.store,self.bank,self.replies,send,lambda row:None,"test")

    def test_skips_first_eight_and_keeps_debit(self):
        original=dump(self.store.doc)
        self.assertEqual(self.exercise(),USED+HELD+120000)
        self.assertEqual(self.sent,["8","9","10","11","12","13"])
        self.store.doc["batches"].pop()
        self.assertEqual(original,dump(self.store.doc))

    def test_changed_ledger(self):
        self.store.sha="other"
        with self.assertRaises(ValueError):
            self.exercise()
        self.assertFalse(self.sent)

    def test_wrong_receipt(self):
        self.replies[0]["usage"]=self.usage(2)
        with self.assertRaises(ValueError):
            self.exercise()
        self.assertFalse(self.sent)

    def test_cumulative_limit_does_not_replace_batch_limit(self):
        import os
        with patch.object(base, "PRIOR", 40_000_000), patch.dict(os.environ, {
                "GITHUB_REPOSITORY": "Tdypositive/Cloud-OpsBench",
                "GITHUB_REF": "refs/heads/research/rca-selective-intervention-2026-12-17"}):
            self.store.doc["batches"][0]["rows"][0]["charge"] = base.PRIOR
            self.assertEqual(self.exercise(), USED + HELD + 120000)
            self.assertEqual(self.sent, ["8","9","10","11","12","13"])
            self.assertFalse(self.store.doc["batches"][1]["rows"][7]["settled"])
