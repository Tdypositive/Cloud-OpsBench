import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch,Mock
from dataclasses import replace
from native_cdea_acquisition import NativeCDEA
from cdea_actions import Check
from adaptive_intervention import layered_decide,run_ordinary_acquisition

class Bound(unittest.TestCase):
    def setUp(self):
        self.hist=[NS(step_id=7,action_type="tool",error=None)]
        effect=dict(outcome="receipt_bound_object_verdict",attributed=[dict(candidate="h",condition="B",after="supported")],conflicts=[],lost=[],lost_local_contrasts=[])
        self.v=dict(B="supported",M="unknown",L="unknown",X="unknown")
        self.l=NS(entries=[dict(step=7)],actions=[dict(ref=7,effect=effect)],
                  state=dict(Q={"h":dict(conditions=dict(B=dict(verdict="supported",positive=[7])))},V={"h":self.v}))
        self.a=NativeCDEA(self.l,None,{},None,{})
        self.d=layered_decide(self.l,self.hist)
        c=Check("validator_read","Tool",{})
        g=frozenset([c.signature])
        self.c=replace(c,decision_groups=((g,g),),read_groups=((g,g),),condition_groups=((g,g,"M"),),
                       candidate_groups=((g,g,"h","M"),),evidence_refs=(7,))
        self.a._dispatch=Mock(side_effect=AssertionError("unexpected dispatch"))
    def attempt(self,checks=None,fresh=True,changed=False):
        plan=("q",checks or [self.c],{})
        self.a._plan=Mock(side_effect=[(plan,0),(None if changed else plan,0)])
        with patch("native_cdea_acquisition.new_native_receipt",return_value=fresh):
            return run_ordinary_acquisition(self.a,self.hist,100,self.d)
    def test_fresh(self):
        self.a._acquire=Mock(return_value="read")
        self.assertEqual(self.attempt(),"read")
        self.assertIsNone(self.attempt())
        self.a._acquire.assert_called_once()
    def test_replan(self):
        self.assertIsNone(self.attempt(changed=True))
        self.assertEqual(self.a.records[-1]['status'],'bound_test_replanned')
    def test_repeat(self):self.attempt(fresh=False)
    def test_stale(self):
        self.d['witnesses'][0]['ref']=6
        self.attempt()
    def test_conflict(self):
        self.l.state['conflicts']=['a']
        self.attempt()
    def test_many(self):self.attempt([self.c,self.c])
    def test_foreign(self):self.attempt([replace(self.c,candidate_groups=((1,frozenset([self.c.signature]),"other","M"),))])
    def test_known(self):
        self.v['M']='supported'
        self.attempt()
    def test_batch(self):self.attempt([replace(self.c,candidate_groups=((1,frozenset([self.c.signature,"b"]),"h","M"),))])
    def test_context(self):self.attempt([replace(self.c,candidate_read_capabilities=(NS(kind="prerequisite_context"),))])
    def test_old_basis(self):self.attempt([replace(self.c,evidence_refs=(6,))])
    def sibling(self):
        c=Check("validator_read","Other",{})
        g=frozenset([c.signature])
        return replace(c,read_groups=((g,g),),condition_groups=((g,g,"B"),),
                       candidate_groups=((g,g,"other","B"),),evidence_refs=(2,))
    def test_binding_only_sibling(self):
        self.a._acquire=Mock(return_value="read")
        self.assertEqual(self.attempt([self.sibling(),self.c]),"read")
    def test_shared_goal(self):
        self.attempt([replace(self.sibling(),read_groups=((1,frozenset(["x","y"])),)),self.c])
    def test_competing_goal(self):
        self.attempt([replace(self.sibling(),competition_groups=((1,frozenset(["y"]),"pair"),)),self.c])
    def test_discovery(self):
        self.attempt([replace(self.sibling(),role="discovery"),self.c])
    def test_different_plan(self):
        self.assertIsNone(self.attempt([self.sibling(),self.c],changed=True))
        self.assertEqual(self.a.records[-1]['status'],'bound_test_replanned')

class Witness(unittest.TestCase):
    def setUp(self):
        self.c=NS(identity="h",scope="snapshot",conditions=dict(B="supported",M="supported",L="supported",X="unknown"))
        self.info=dict(competition_scope_key=["scope","target"],bounded_discrimination=dict(domain="local",coverage_refs=[1,-1],
                  rival_counterwitnesses={"r":dict(predicate="p",refs=[-1])}))
        self.entries=[dict(step=i,status="observed") for i in (1,-1)]
    def audit(self,ref=-1):
        from cdea_online_state import scoped_witness_sources
        return scoped_witness_sources([(self.c,self.info)],self.entries,ref)
    def test_scoped(self):
        self.assertEqual(self.audit()[0]["rival"],"r")
        self.assertEqual(self.c.conditions['X'],'unknown')
    def test_basis_only(self):self.assertFalse(self.audit(1))
    def test_missing(self):
        self.entries.pop(0)
        self.assertFalse(self.audit())
    def test_failure(self):
        self.entries[1]["error"]="failed"
        self.assertFalse(self.audit())
    def test_conflict_l(self):
        self.c.conditions["L"]="conflict"
        self.assertFalse(self.audit())
