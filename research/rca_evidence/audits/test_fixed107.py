from unittest import TestCase
from types import SimpleNamespace as NS
import json

from fixed107 import MARKER, fixture, timeline, delta, check_delivery, inspect_reads
from unittest.mock import patch


def joint(*names):
    return {name:dict(B=[1,-1], M=[1,-1,3]) for name in names}


def compare(old, new):
    return delta(old, new, lambda name: name=="right")[0]


class Pairing(TestCase):
    def test_delayed_requires_later_native_and_shared_reference(self):
        old = [(1,{}),(3,{})]
        new = [(1,{}),(-1,{}),(3,joint("right","other"))]
        change = compare(old,new)
        for key in ("delayed","early_B_later_M","gain","mixed","new_wrong"):
            self.assertEqual(change[key],1)
        new[-1][1]["right"]["M"] = [3]
        self.assertEqual(compare(old,new)["early_B_later_M"],0)

    def test_native_gain_precedes_followup_at_same_position(self):
        change = compare([(1,{}),(3,{})],[(1,{}),(-1,{}),(3,joint("right")),(-3,joint("right"))])
        self.assertEqual(change["delayed"],1)

    def test_immediate_is_not_first_dispatch(self):
        change = compare([(1,{}),(3,{})],[(1,{}),(-1,{}),(3,{}),(-3,joint("right"))])
        self.assertEqual(change["immediate"],1)

    def test_withdrawal_and_loss(self):
        old = [(1,{}),(3,joint("right"))]
        change = compare(old,[(1,{}),(-1,joint("right")),(3,joint("other"))])
        self.assertEqual((change["temporary_gain"],change["gain"],change["loss"]),(1,0,1))

    def test_reject_orphan_duplicate_or_missing(self):
        for bad in ([(-1,{})],[(1,{}),(-2,{})],[(1,{}),(-1,{}),(-1,{})],[(1,{}),(1,{})]):
            with self.assertRaises(ValueError):
                timeline(bad)
        with self.assertRaises(ValueError):
            compare([(1,{}),(3,{})],[(1,{})])

    def test_repeated_delivery_costs_multiple_prompts(self):
        record = dict(tool="Read",arguments={},status="observed",error=None,observation="x")
        extra = MARKER+json.dumps([dict(record,ref=-1,after_native=1)])
        base = [dict(prompt="p"+fixture.REMINDER)]*3
        steps = base[:1]+[dict(prompt="p"+extra+fixture.REMINDER)]*2
        tok = NS(encode_ordinary=list)
        stats = check_delivery(base,steps,[dict(record,step=-1)],tok)
        self.assertEqual(stats["receipt_copies"],2)
        self.assertEqual(stats["proxy_tokens"],2*len(extra))
        with self.assertRaises(ValueError):
            check_delivery(base,steps,[dict(record,step=-2)],tok)

    def test_same_scope_split_and_strict_unlock(self):
        a = dict(candidate="a",scope=["q"],axis="B",status="resolved",verdict="supported",refs=[-1])
        b = dict(a,candidate="b",verdict="refuted",refs=[1])
        c = dict(a,axis="M",status="blocked",verdict="unknown",refs=[])
        d = dict(c,status="actionable",checks=[dict(basis=-1)])
        history = dict(frames=[dict(step=1,changes=[b,c]),dict(step=-1,changes=[a,d])])
        obs = [dict(step=k,tool=str(k),arguments={}) for k in (1,-1,2)]
        with patch("fixed107.registry"), patch("fixed107.canonical",side_effect=lambda t,*_:t):
            first = inspect_reads(obs,[],history,None,None)
            self.assertEqual((first["split"],first["unlock"]),(1,1))
            b["scope"] = ["different"]
            d["checks"][0]["basis"] = 1
            second = inspect_reads(obs,[],history,None,None)
            self.assertEqual((second["split"],second["unlock"]),(0,0))
