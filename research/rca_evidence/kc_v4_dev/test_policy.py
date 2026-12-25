"""Pure tests: no network, archives, providers, or benchmark inputs."""
import unittest
from dataclasses import replace
from .planner import Goal, Query, Read, Snapshot, choose
from .kubernetes import parse, quantity, examine, Receipt
from .native import diagnostic_packet

K=lambda name:(name,)
Q=lambda name:Query("deployments","fiction",name)
def g(k,c,axis="M",w=""):
    return Goal(K(k),K(c),axis,K("object"),w)
def rd(n,needs,out,basis=(1,),ind=()):
    return Read(Q(n),frozenset(K(x) for x in needs),frozenset(K(x) for x in out),
                frozenset(basis),frozenset(K(x) for x in ind))
def pick(s,attempt=()):return choose(s,attempted=set(attempt),observed={1,2,3,4})


class Planner(unittest.TestCase):
    def test_dynamic_nway(self):
        for n in (1,3,5):
            s=Snapshot()
            for i in range(n):s.goals.add(g(str(i),str(i),w="w"+str(i)))
            s.reads={rd("wide",[],[str(i) for i in range(n)]),rd("weak",[],["unrelated"])}
            x=pick(s);self.assertEqual(x.query,Q("wide"));self.assertEqual(x.score,(0,n*(n-1)//2,n,0,0))
    def test_shared_predicate_not_counted_as_independent(self):
        s=Snapshot();s.goals={g("same",str(i),w="same") for i in range(5)}
        s.reads={rd("one",[],["same"],(1,2))}
        self.assertEqual(pick(s).score,(0,0,1,0,0))
    def test_and_or_and_unreachable(self):
        s=Snapshot();s.goals={g("result","a")};s.reads={rd("last",["left","right"],["result"]),rd("left",[],["left"])}
        self.assertIsNone(pick(s).query)
        s.reads.add(rd("right",[],["right"]));self.assertEqual(pick(s).reason,"yield_symmetric")
        s.facts[K("left")]=frozenset({1});self.assertEqual(pick(s).query,Q("right"))
        s.facts[K("right")]=frozenset({1});self.assertEqual(pick(s).query,Q("last"))
        s.reads.add(rd("alternative",[],["result"]));self.assertEqual(pick(s).reason,"yield_symmetric")
        self.assertEqual(pick(s,[Q("alternative")]).query,Q("last"))
    def test_unattainable_due_to_reuse_cycle(self):
        s=Snapshot();s.goals={g("Y","c")};s.reads={rd("one",[],["X"]),rd("one",["X"],["Y"])}
        self.assertIsNone(pick(s).query)
        s.reads={rd("one",["Y"],["X"]),rd("two",["X"],["Y"])};self.assertIsNone(pick(s).query)
    def test_tier_order_and_no_double_count(self):
        s=Snapshot();s.goals={g('broken','C','M'),g('h1','A',w='a'),g('h2','B',w='b'),g('link','C','L')}
        s.reads={rd('independent',[],['broken'],(3,),['broken']),rd('contrast',[],['h1','h2']),rd('l',[],['link'])}
        s.conflicts={K('broken'):frozenset({1,2})};s.sources={1:('A',),2:('A',),3:('B',)}
        self.assertEqual(pick(s).query,Q('independent'))
        self.assertEqual(pick(s,[Q('independent')]).query,Q('contrast'))
        self.assertEqual(pick(s,[Q('independent'),Q('contrast')]).query,Q('l'))

    def test_axes_and_collision(self):
        for axis in ["B","M","L","X","context"]:
            s=Snapshot();s.goals={g("p","cc",axis)};s.reads={rd("ob",[],["p"])}
            self.assertEqual(pick(s).query,Q("ob"))
        a=g("f","c");s=Snapshot(goals={a},reads={rd("try",[],["f"],(3,),["f"])},conflicts={K("f"):frozenset({1,2})},
                    sources={1:("a",),2:("a",),3:("a",)})
        self.assertIsNone(pick(s).query);s.sources[3]=("independent",);self.assertEqual(pick(s).score[0],1)
        s.reads={rd("try",[],["f"],(4,),["f"])};self.assertIsNone(pick(s).query)
    def test_renamed_symmetries_and_feedback(self):
        for a,b in [('a','z'),('z','a'),('cedar','lily')]:
            s=Snapshot(goals={g('same','cc')},reads={rd(a,[],['same']),rd(b,[],['same'])})
            self.assertEqual(pick(s).reason,'yield_symmetric');s.facts[K('same')]=frozenset({1});self.assertIsNone(pick(s).query)
    def test_no_missing_basis(self):
        s=Snapshot(goals={g('a','cc')})
        for basis in [(),(99,)]:
            s.reads={rd('evil',[],['a'],basis)};self.assertIsNone(pick(s).query)
    def test_quantity(self):
        self.assertEqual(quantity("cpu","1000m"),quantity("cpu","1"))
        self.assertEqual(quantity("requests.memory","1Gi"),quantity("requests.memory","1024Mi"))
        for dim,val in [("pods","0.5"),("cpu","10Mi"),("memory","4m"),("pods","-1"),("memory","NaN")]:
            self.assertIsNone(quantity(dim,val))
    def test_packets(self):
        pkt=dict(model="qwen3.8-flash",temperature=0.0,max_tokens=4096,messages=[dict(role="user",content="fixed")])
        self.assertEqual(diagnostic_packet(pkt,"A0"),pkt)
        self.assertEqual(diagnostic_packet(pkt,"K0"),diagnostic_packet(pkt,"KC-parent"))
        for k,v in [('temperature',False),('max_tokens',True),('model','wrong'),('extra_body',{})]:
            with self.assertRaises(ValueError):diagnostic_packet(dict(pkt,**{k:v}),"KC-parent")
        with self.assertRaises(ValueError):diagnostic_packet(pkt,"KCS")


def dep(n="cedar",rs="amber-rs",failure=True,avail=0,total=0,created=0,uid="",account="synth-sa"):
    return (f"Name: {n}\nNamespace: fiction\n"+(f"UID: {uid}\n" if uid else "")+
            f"Replicas: 3 desired | 0 updated | {total} total | {avail} available | {max(0,3-avail)} unavailable\n"
            f"Pod Template:\n  Service Account: {account}\nConditions:\n  Type Status Reason\n  "+
            ("ReplicaFailure True FailedCreate" if failure else "Progressing True NewReplicaSetCreated")+
            f"\nNewReplicaSet: {rs} ({created}/3 replicas created)\n")
def rs(n="amber-rs",owner="cedar",event=None,count=0,uid="",owner_uid="",account="synth-sa"):
    message=event if event is not None else quota_event()
    return (f"Name: {n}\nNamespace: fiction\n"+(f"UID: {uid}\n" if uid else "")+
            (f"Owner UID: {owner_uid}\n" if owner_uid else "")+f"Controlled By: Deployment/{owner}\nReplicas: {count} current / 3 desired\n"+
            f"Pod Template:\n  Service Account: {account}\nEvents:\n  Type Reason Age From Message\n"+
            "".join("  Warning FailedCreate 12s replicaset-controller "+v+"\n" for v in message.splitlines()))
def quota_event(obj="budget", numbers="requested: pods=1, used: pods=3, limited: pods=3"):
    return f'Error creating: pods "synthetic" is forbidden: exceeded quota: {obj}'+(", "+numbers if numbers else "")
def quota(n="budget"):
    return f"Name: {n}\nNamespace: fiction\nResource  Used  Hard\n--------  ----  ----\npods  3  3\n"
def account_event(n="synth-sa"):
    return f'Error creating: pods "synthetic" is forbidden: error looking up service account fiction/{n}: serviceaccount "{n}" not found'
def snap(items):
    records=[]
    for q,raw in items:
        got=parse(q,raw);records.append(Receipt(len(records)+1,"native","DescribeResource","{}",q,raw,None,got,
                                                "supported_view" if got else "unparsed_or_unavailable"))
    return examine(records,"fiction",lambda q:q.namespace=="fiction")
D=Q("cedar");R=Query("replicasets","fiction","amber-rs")
class Domain(unittest.TestCase):
    def test_no_forced_mechanism(self):
        s=snap([(D,dep())]);self.assertEqual(len(s.candidates),3);self.assertEqual(pick(s).query,R)
        self.assertTrue(all(v["M"][0]=="unknown" for v in s.candidates.values()))
        s=snap([(D,dep()),(R,rs())]);target=("fiction","cedar","quota","budget","pods")
        self.assertEqual([s.candidates[target][k][0] for k in "BMLX"],["supported","supported","unknown","unknown"])
        self.assertIn(("fiction","cedar","other","",""),s.candidates)
    def test_numeric_or_identity_does_not_prove_others(self):
        for text,state in [(quota_event(numbers="requested: pods=1, used: pods=2, limited: pods=3"),"conflict"),
                           (quota_event(numbers="requested: pods=1, used: pods=3, limited: cpu=3"),"unknown"),
                           (quota_event(numbers="requested: pods=1Mi, used: pods=3, limited: pods=3"),"unknown")]:
            s=snap([(D,dep()),(R,rs(event=text))]);self.assertTrue(all(c["M"][0] in ("unknown",state) for c in s.candidates.values()))
            self.assertTrue(all(c["L"][0]==c["X"][0]=="unknown" for c in s.candidates.values()))
        s=snap([(D,dep()),(R,rs(event=account_event()))])
        self.assertEqual(s.candidates[("fiction","cedar","account","synth-sa","")]["M"][0],"supported")
        s=snap([(D,dep()),(R,rs(event=account_event("other-sa")))])
        self.assertTrue(all(c["M"][0]=="unknown" for c in s.candidates.values()))
    def test_n_real_dimensions(self):
        for n in (1,3,5):
            dims=['count/res'+str(i) for i in range(n)];data=", ".join(k+"=1" for k in dims)
            s=snap([(D,dep()),(R,rs(event=quota_event(numbers=f"requested: {data}, used: {data}, limited: {data}")))])
            self.assertEqual(sum(v["M"][0]=="supported" for v in s.candidates.values()),n)
    def test_conflicts_unavailability_rollouts(self):
        self.assertIsNone(parse(D,dep(avail=2,total=0)))
        bad=[[(D,dep()),(R,rs(owner="not-cedar"))],[(D,dep(uid="u1")),(R,rs(owner_uid="u2"))],
             [(D,dep(uid="abc")),(D,dep(uid="def")),(R,rs())],[(D,dep(created=3)),(R,rs(count=0))],
             [(D,dep()),(R,rs().replace("Controlled By:", "Controlled By: Deployment/other\nControlled By:"))],
             [(D,dep()),(R,"no observation")]]
        for items in bad:
            s=snap(items);self.assertFalse(any(c["M"][0]=="supported" for c in s.candidates.values()))
            self.assertIsNone(pick(s,[q for q,_ in items]).query)
        self.assertFalse(snap([(D,dep(failure=False))]).candidates)
    def test_reverse_dependency_and_still_unknown(self):
        r=rs(event=quota_event(numbers=""));s=snap([(R,r)])
        self.assertEqual(pick(s,[R]).query,D)
        s=snap([(R,r),(D,dep())]);rq=Query("resourcequota","fiction","budget")
        self.assertEqual(pick(s,[D,R]).query,rq)
        s=snap([(R,r),(D,dep()),(rq,quota())]);self.assertIsNone(pick(s,[D,R,rq]).query)
        self.assertTrue(all(c["M"][0]=="unknown" for c in s.candidates.values()))
    def test_old_replica_is_not_the_current_replica(self):
        old=Query("replicasets","fiction","historical-rs")
        panel=[(D,dep()),(old,rs(n=old.name))]
        s=snap(panel)
        self.assertEqual(pick(s,[D,old]).query,R)
        self.assertFalse(any(v["M"][0]=="supported" for v in s.candidates.values()))
        s=snap(panel+[(R,rs())]);self.assertFalse(s.conflicts)
        self.assertEqual(sum(v["M"][0]=="supported" for v in s.candidates.values()),1)
    def test_malformed_or_unknown_alone_is_not_conflict_or_negative(self):
        s=snap([(D,"partial not named")]);self.assertFalse(s.candidates);self.assertFalse(s.conflicts)
        s=snap([(D,dep()),(R,"unavailable")]);self.assertFalse(s.conflicts)
        self.assertTrue(all(v["M"][0]=="unknown" for v in s.candidates.values()))
    def test_multiple_quotas_no_lexical_choice(self):
        s=snap([(D,dep()),(R,rs(event=quota_event("zeta","")+"\n"+quota_event("alpha","")))])
        self.assertEqual(pick(s,[D,R]).reason,"yield_symmetric")
if __name__=="__main__":unittest.main()
