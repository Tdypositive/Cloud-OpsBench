"""Case-free source and authority boundaries of the optional CDEA presentation."""
import copy
from dataclasses import replace
from types import SimpleNamespace as NS
import unittest
from pydantic import BaseModel
from cdea_actions import Check, CandidateReadCapability
from cdea_yield_context import optional_prerequisite, _typed_goal, displayed_bindings
from observation_helpers import action_key

class Params(BaseModel):
    object: str

class YieldOption(unittest.TestCase):
    def setUp(self):
        self.h=h="one@unit/x";self.peer=g="two@unit/x";self.scope=s=("predicate-domain","ns","unit/x","record")
        self.args={"object":"x"};self.tool="InspectWindow";ref=4
        c=Check("validator_read",self.tool,self.args,evidence_refs=(ref,))
        batch=goal=frozenset({c.signature});k="M"
        cap=CandidateReadCapability(batch,goal,h,k,s,"prerequisite_context","version_relation","fixture_validator",(ref,))
        self.c=replace(c,candidate_read_capabilities=(cap,),read_groups=((batch,goal),),
                       condition_groups=((batch,goal,k),),candidate_groups=((batch,goal,h,k),))
        self.plan=[self.c];self.ledger=NS(entries=[dict(step=ref,status="observed",error=None,tool="InspectIdentity")],
            namespace="ns",attempted=set(),state=dict(Q={x:dict(scope=s,conditions={"B":dict(verdict="supported",positive=[ref])}) for x in (h,g)},
            V={x:dict(B="supported",M="unknown",L="unknown",X="unknown") for x in (h,g)}))
        self.d=dict(mode="yield",tier="observation",reason="new_bound_object_finding",
            witnesses=[dict(ref=ref,candidate=x,condition="B",verdict="supported") for x in (h,g)])
        self.ac=NS(_plan=lambda:(("plan",self.plan,{}),0),registry={self.tool:NS(args_schema=Params)})
        self.recent=[{"ref":ref}];self.visible={ref};self.previous=()
    def option(self):
        got=optional_prerequisite(self.ledger,self.ac,self.d,self.recent,self.visible,self.previous)
        return got[0] if got else None
    def test_one_exact_scope_no_actions_or_verdicts(self):
        orig=copy.deepcopy(self.ledger.state);o=self.option();self.assertEqual(
            {k:o[k] for k in ("tool","arguments","basis_ref","candidate","unresolved")},dict(tool=self.tool,arguments=self.args,basis_ref=4,candidate=self.h,unresolved="M"))
        self.assertEqual(orig,self.ledger.state);self.assertFalse(self.ledger.attempted)
    def test_no_fresh_basis(self): self.recent=[];self.assertIsNone(self.option())
    def test_absent_from_request(self):self.visible=set();self.assertIsNone(self.option())
    def test_wrong_scope(self):self.ledger.state["Q"][self.peer]["scope"]=("different",);self.assertIsNone(self.option())
    def test_other_target_not_covered_by_shared_scope(self):
        old=self.peer;new="other@unit/else";self.d['witnesses'][1]['candidate']=new
        for k in ('Q','V'):self.ledger.state[k][new]=self.ledger.state[k].pop(old)
        self.assertIsNone(self.option())
    def test_unobserved(self):self.ledger.entries[-1]["status"]="unknown";self.assertIsNone(self.option())
    def test_error(self):self.ledger.entries[-1]["error"]="unavailable";self.assertIsNone(self.option())
    def test_conflicting_snapshot(self):self.ledger.state["conflicts"]=[4];self.assertIsNone(self.option())
    def test_unknown_root(self):self.ledger.state['V'][self.h]['B']='unknown';self.assertIsNone(self.option())
    def test_resolved(self):self.ledger.state['V'][self.h]['M']='supported';self.assertIsNone(self.option())
    def test_peer_refuted(self):self.ledger.state['V'][self.peer]['L']='refuted';self.assertIsNone(self.option())
    def test_unregistered(self):self.ac.registry={};self.assertIsNone(self.option())
    def test_previously_attempted(self):self.ledger.attempted.add(action_key(self.tool,self.args));self.assertIsNone(self.option())
    def test_ambiguous_checks(self):self.plan.append(replace(self.c,arguments={'object':'alternative'}));self.assertIsNone(self.option())
    def test_two_candidate_capabilities(self):
        cap=self.c.candidate_read_capabilities[0];self.plan[0]=replace(self.c,candidate_read_capabilities=(cap,replace(cap,candidate=self.peer)));self.assertIsNone(self.option())
    def test_changed_ref(self):
        cap=self.c.candidate_read_capabilities[0];self.plan[0]=replace(self.c,candidate_read_capabilities=(replace(cap,basis_refs=(3,)),));self.assertIsNone(self.option())
    def test_not_prerequisite(self):
        cap=self.c.candidate_read_capabilities[0];self.plan[0]=replace(self.c,candidate_read_capabilities=(replace(cap,kind='direct_discriminator'),));self.assertIsNone(self.option())
    def test_goals_not_closed(self):self.plan[0]=replace(self.c,read_groups=());self.assertIsNone(self.option())
    def test_competing_goals(self):self.plan[0]=replace(self.c,competition_groups=(("another",),));self.assertIsNone(self.option())
    def test_typed_prior_still_grounded(self):
        self.previous=((_typed_goal(self.c),frozenset({4})),);self.assertIsNone(self.option())
    def test_prior_basis_no_longer_bound(self):
        self.previous=((_typed_goal(self.c),frozenset({2})),);self.assertIsNotNone(self.option())
    def test_changed_predicate_same_wire(self):
        cap=self.c.candidate_read_capabilities[0]
        other=replace(self.c,candidate_read_capabilities=(replace(cap,predicate="different_observation"),))
        self.previous=((_typed_goal(other),frozenset({4})),);self.assertIsNotNone(self.option())
    def test_different_yield(self):self.d['reason']='startup';self.assertIsNone(self.option())
    def test_multiple_deltas(self):self.recent.append({'ref':3});self.assertIsNone(self.option())
    def test_remaining_not_an_input(self):
        self.ac.tools=NS(remaining=0);self.assertIsNotNone(self.option())

class TemporalProjection(unittest.TestCase):
    """Real projection → real receipt append / C reconstruction → projection.
    Only the available validator plan and Q for the fake test domain are supplied.
    """
    def fixture(self,prior='exact',delivered=True,step=2):
        from unittest.mock import patch
        from test_cdea_online_state import OnlineStateTests
        from native_cdea_acquisition import NativeCDEA
        import cdea_online_state as co
        base=OnlineStateTests();base.setUp();base.alerts()
        sample=YieldOption();sample.setUp(); ledger=base.ledger
        ac=NativeCDEA.__new__(NativeCDEA);ac._frontier_cache=None;ac.ledger=ledger
        ac.registry=sample.ac.registry;ac.tools=NS(remaining=9)
        def wire(ref,mode):
            c=sample.c;cap=c.candidate_read_capabilities[0]
            cap=replace(cap,basis_refs=(ref,))
            if mode=='scope':cap=replace(cap,scope=('different',))
            if mode=='predicate':cap=replace(cap,predicate='another_observable')
            if mode=='candidate':cap=replace(cap,candidate=sample.peer)
            return replace(c,evidence_refs=(ref,),candidate_read_capabilities=(cap,),
                           candidate_groups=((cap.label,cap.goal,cap.candidate,cap.condition),))
        checks=[]
        ac._plan=lambda:(('test-typed-validator',checks,{}),0)
        checks[:]=[wire(1,prior)] if prior!='conditional' else []
        conditional=dict(wire={'tool':sample.tool,'arguments':sample.args},basis_refs=[1],comparison_goal=None)
        with patch.object(co,'scoped_stalls',side_effect=lambda q,s:s), \
             patch('cdea_dependency_plan.dependency_plan',return_value=conditional):
            first=ledger.project(ac,9,{('fixture',)} if prior!='none' else set(),request_step=1,
                                 visible_refs={1})
            if prior!='none':
                self.assertIn('"tool": "InspectWindow"',first)
            from test_asrs_code_defect import add
            old=ledger.state['C'];add(ledger,'GetResources',base.fx.labels,base.fx.label_raw)
            self.assertEqual(ledger.state['C'],{'mode':'pending_reassessment'})
            self.assertIsNot(old,ledger.state['C'])
            for h in (sample.h,sample.peer):
                q=copy.deepcopy(sample.ledger.state['Q'][h])
                q['conditions']['B']['positive']=[2] if prior=='replaced' else [1,2]
                ledger.state['Q'][h]=q;ledger.state['V'][h]=copy.deepcopy(sample.ledger.state['V'][h])
            d=dict(sample.d,witnesses=[dict(w,ref=2) for w in sample.d['witnesses']])
            checks[:]=[wire(2,'exact')]
            delivered_text=first if delivered is True else (first+first if delivered=='twice' else 'native static tool catalogue')
            second=ledger.project(ac,8,set(),request_step=step,visible_refs={1,2},intervention=d,
                                  previous_prompt='native prefix'+delivered_text+'suffix')
            return '"optional_prerequisite"' in second
    def test_last_material_is_not_repeated_after_append(self):self.assertFalse(self.fixture())
    def test_stale_or_nondelivered_is_not_an_offer(self):
        for sent,step in ((False,2),('twice',2),(True,3)):
            with self.subTest(sent=sent,step=step):self.assertTrue(self.fixture(delivered=sent,step=step))
    def test_same_wire_but_new_or_nondirected_goal_retained(self):
        for prior in ('none','scope','predicate','candidate','replaced','conditional'):
            with self.subTest(prior=prior):self.assertTrue(self.fixture(prior))
