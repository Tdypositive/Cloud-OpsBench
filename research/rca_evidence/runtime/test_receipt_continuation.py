from dataclasses import replace
from types import SimpleNamespace
import unittest

from asrs_decision import Candidate,Finding
from cdea_actions import Check
from cdea import advice_decision
from cdea_service_parameters import parameter_input
from evidence_ledger import EvidenceLedger


def read(name,ref,h):
    c=Check("validator_read","Inspect",{"name":name},evidence_refs=(ref,))
    group=frozenset({c.signature})
    return replace(c,read_groups=((group,group),),condition_groups=((group,group,"M"),),
                   candidate_groups=((group,group,h,"M"),))


class Continuation(unittest.TestCase):
    def setUp(self):
        self.x=read("aa",1,"x")
        self.y=read("zz",-2,"y")
        self.effect=dict(receipt=-2,outcome="receipt_bound_object_verdict",
             attributed=[dict(candidate="y",condition="B",after="supported",refs=[-2])])
        self.state=dict(E=[1,-2],A=[dict(ref=-2,status="observed",effect=self.effect)],
             V={"y":dict(B="supported",M="unknown",L="unknown",X="unknown")},
             Q={"y":dict(conditions={"B":dict(positive=[-2])})},candidate_sets={"sets":[]})

    def choose(self,*pool,limit=0):
        return advice_decision("test",pool,limit,candidate_state=self.state)

    def test_fresh_bound_tie(self):
        result=self.choose(self.x,self.y)
        self.assertEqual(result["selected"],self.y.signature)
        self.assertEqual(result["reason"],"continue_verified_candidate_gap")
        self.assertEqual(result["selected"],self.choose(self.y,self.x,limit=100)["selected"])
        self.assertEqual(self.choose(read("zz",1,"x"),read("aa",-2,"y"))["selected"],read("aa",-2,"y").signature)

    def test_stale_or_conflicted(self):
        for field,value in (("receipt",1),("outcome","repeat"),("lost",[1]),("conflicts",[1])):
            self.state["A"][-1]["effect"]=dict(self.effect,**{field:value})
            self.assertEqual(self.choose(self.x,self.y)["selected"],self.x.signature)

    def test_no_transfer_or_multiple_winners(self):
        for other in (read("zz",-2,"z"),read("zz",1,"y"),replace(self.y,evidence_refs=(1,-2))):
            self.assertEqual(self.choose(self.x,other)["selected"],self.x.signature)
        self.assertEqual(self.choose(self.x,self.y,read("bb",-2,"y"))["selected"],self.x.signature)
        self.state["V"]["y"]["L"]="refuted"
        self.assertEqual(self.choose(self.x,self.y)["selected"],self.x.signature)

    def test_binding_uses_service_port(self):
        ledger=EvidenceLedger("lab")
        def append(kind,raw):
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name="DescribeResource",
                action_input=dict(resource_type=kind,name="web",namespace="lab"),error=None,
                observation="Name: web\nNamespace: lab\n"+raw))
        append("deployments","NewReplicaSet: web-rs")
        c=Candidate("h@app/web","snapshot",Finding(frozenset({1})),Finding(),Finding(),Finding())
        offer=dict(tool="CheckServiceConnectivity",arguments=dict(namespace="lab",service_name="web",port=7000),basis=1)
        info=dict(next_checks=[offer],probe_context=dict(port_effect_candidates=[
            dict(cause="h",pod_ip="10.0.0.1",working_candidate_port=7000)]))
        self.assertEqual(parameter_input(ledger,c,info)[0]["tool"],"DescribeResource")
        raw="Selector: app=web\nPort: web 90/TCP\nTargetPort: 7000/TCP\nEndpoints: 10.0.0.1:7000"
        append("services",raw)
        new,=parameter_input(ledger,c,info)
        self.assertEqual((new["basis"],new["arguments"]["port"]),(2,90))
        self.assertEqual(offer["arguments"]["port"],7000)
        append("svc",raw.replace("90/TCP","91/TCP"))
        self.assertEqual(parameter_input(ledger,c,info),[])

    def test_both_planners_revalidate_without_linkage_credit(self):
        from advisor_plan import candidate_choices
        from snapshot_read_plan import snapshot_read_plan
        from pydantic import BaseModel
        class Describe(BaseModel):
            namespace:str
            name:str
            resource_type:str
        class Connect(BaseModel):
            namespace:str
            service_name:str
            port:int
        registry={k:SimpleNamespace(args_schema=v) for k,v in
                  [("DescribeResource",Describe),("CheckServiceConnectivity",Connect)]}
        ledger=EvidenceLedger("lab")
        def append(tool,args,raw):
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,action_name=tool,
                action_input=args,error=None,observation=raw))
        append("DescribeResource",dict(namespace="lab",name="web",resource_type="deployments"),
               "Name: web\nNamespace: lab\nNewReplicaSet: web-rs")
        yes=Finding(frozenset({1}))
        c=Candidate("h@app/web","snapshot",yes,yes,Finding(),Finding())
        offer=dict(tool="CheckServiceConnectivity",arguments=dict(namespace="lab",service_name="web",port=7000),
                   basis=1,supports="Check the peer port",challenges="Peer remains unknown")
        info=dict(validator="demo",next_checks=[offer],next_check_obligations=["L"],
                  read_goal_kind="local_link_test",probe_context=dict(port_effect_candidates=[
                  dict(cause="h",pod_ip="10.0.0.1",working_candidate_port=7000)]))
        def plan():
            evaluated=[(c,info)]
            batch=candidate_choices(evaluated,ledger,registry,None)
            p,a=snapshot_read_plan(evaluated,c.identity,ledger,registry,set(),None,"cdea",multi_candidate=True)
            if a:
                check,=batch[1]
                self.assertFalse(check.condition_groups or check.decision_groups)
                self.assertFalse(p["candidate_read_sets"][0]["condition_targets"])
                self.assertEqual(check.arguments,a["arguments"])
            return a
        first=plan()
        self.assertEqual(first["tool"],"DescribeResource")
        append(first["tool"],first["arguments"],"Name: web\nNamespace: lab\nSelector: app=web\n"
               "Port: web 90/TCP\nTargetPort: 7000/TCP\nEndpoints: 10.0.0.1:7000")
        second=plan()
        self.assertEqual(second["arguments"]["port"],90)
        append(second["tool"],second["arguments"],"Connection failed")
        self.assertIsNone(plan())
        self.assertEqual(info["read_goal_kind"],"local_link_test")
