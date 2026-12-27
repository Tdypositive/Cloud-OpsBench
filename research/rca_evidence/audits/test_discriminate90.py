"""Synthetic controls for scope, complete versus partial witnesses and time ambiguity."""
import unittest
from unittest.mock import patch

from discriminate90 import (capacity_bound, feedback, gap, plan, shared_offset,
                            timing, topology, scope)
from test_evidence88 import empty, append, REG


def setup_topology(self_match=False,reverse=False):
    l=empty()
    labels="group: p" if self_match else "group: target"
    replicas=3 if self_match else 1
    def describe(kind,name,more):
        append(l,"DescribeResource",f"Name: {name}\nNamespace: n\n"+more+"\n",
               resource_type=kind,namespace="n",name=name)
    describe("pod","new","Status: Pending\nLabels: "+labels.replace(": ","="))
    describe("replicaset","rs",f"Replicas: {replicas} current / {replicas} desired")
    describe("deployment","target",f"NewReplicaSet: rs (1/1)\nReplicas: {replicas} desired | 1 updated")
    manifest=f"""kind: Deployment
metadata: {{name: target, namespace: n}}
spec:
  replicas: {replicas}
  template:
    metadata:
      labels: {{{labels}}}
    spec:
      affinity:
        podAntiAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
          - labelSelector:
              matchLabels: {{group: p}}
            topologyKey: rack
"""
    append(l,"GetAppYAML",manifest,app_name="target")
    peers=["a 1/1 Running 0 2s 10.0.0.1 x","b 1/1 Running 0 2s 10.0.0.2 y"]
    append(l,"GetResources","NAME READY STATUS RESTARTS AGE IP NODE\n"+"\n".join(peers[::-1] if reverse else peers),
           namespace="n",resource_type="pods",label_selector="group=p",output_wide=True)
    describe("pod","a","IP: 10.0.0.1\nNode: x\nStatus: Running\nLabels: group=p")
    s=dict(app="target",rs="rs",pod="new",p=(1,l.raw(1)),owner=(2,l.raw(2)),refs=[1,2],
           nodes={"x":{"rack":"east"},"y":{"rack":"west"}},disabled={"y"})
    return l,s,describe


class Topology(unittest.TestCase):
    def test_absent_is_unknown(self):
        l,s,_=setup_topology()
        r,next_peer=topology(l,s)
        self.assertEqual((r["result"],next_peer),("open",(5,"b")))
        self.assertEqual(r["verified_disabled"],0)

    def test_verify_excluded(self):
        l,s,describe=setup_topology()
        describe("pods","b","IP: 10.0.0.2\nNode: y\nStatus: Running\nLabels: group=p")
        r,offer=topology(l,s)
        self.assertIsNone(offer)
        self.assertEqual(r["result"],"occupied_all")
        self.assertEqual(r["verified_disabled"],1)
        self.assertFalse(r["strict_exclusion"])
        self.assertIn(7,r["refs"])

    def test_moved_peer(self):
        l,s,describe=setup_topology()
        describe("pods","b","IP: 10.0.0.2\nNode: x\nStatus: Running\nLabels: group=p")
        self.assertEqual(topology(l,s),(None,None))

    def test_label_disagreement(self):
        l,s,describe=setup_topology()
        describe("pods","b","IP: 10.0.0.2\nNode: y\nStatus: Running\nLabels: group=other")
        r,offer=topology(l,s)
        self.assertEqual(r["result"],"open")
        self.assertIsNone(offer)

    def test_reorder(self):
        a=setup_topology()
        b=setup_topology(reverse=True)
        self.assertEqual(topology(*a[:2]),topology(*b[:2]))

    def test_domain_not_node_count(self):
        l,s,_=setup_topology()
        s["nodes"]["y"]["rack"]="east"
        r,offer=topology(l,s)
        self.assertEqual(r["result"],"occupied_all")
        self.assertEqual(r["domains"],1)
        self.assertIsNone(offer)

    def test_missing_domain(self):
        l,s,_=setup_topology(True)
        s["nodes"]["y"]={}
        self.assertEqual(topology(l,s),(None,None))

    def test_self_capacity(self):
        l,s,_=setup_topology(True)
        r,_=topology(l,s)
        self.assertEqual(r["result"],"self_capacity")
        self.assertEqual(r["shortfall_lower_bound"],1)
        self.assertEqual(r["verified_disabled"],0)

    def test_owner_disagreement(self):
        l,s,_=setup_topology(True)
        s["rs"]="other"
        self.assertEqual(topology(l,s),(None,None))

    def test_desired_conflict(self):
        l,s,_=setup_topology(True)
        s["owner"]=(2,"Replicas: 4 current / 4 desired")
        self.assertEqual(topology(l,s),(None,None))

    def test_self_demand_edge(self):
        rule=dict(matchLabels={"x":"y"})
        self.assertEqual(capacity_bound(2,{"x":"y"},rule,["a","b"]),0)
        self.assertEqual(capacity_bound(2,{"x":"y"},rule,["a","a"]),1)
        self.assertIsNone(capacity_bound(2,{"x":"z"},rule,["a","a"]))
        self.assertIsNone(capacity_bound(True,{"x":"y"},rule,["a"]))

    def test_renamed_predicate(self):
        for key,v in [("kind","a"),("service","b")]:
            rule=dict(matchExpressions=[dict(key=key,operator="In",values=[v])])
            self.assertEqual(capacity_bound(4,{key:v},rule,["east","west"]),2)

    def test_conflict(self):
        l=empty()
        l.state["conflicts"]=[1]
        self.assertIsNone(scope(l))

    def test_never_choose_by_answer(self):
        with self.assertRaises(ValueError):
            plan(empty(),REG,"wrong")

    def test_stop_on_capacity_only(self):
        with patch("discriminate90.previous",return_value=("anti_peer",{"basis":5})), \
             patch("discriminate90.evaluate_gap",return_value=(dict(kind="topology",result="self_capacity"),None)):
            self.assertEqual(plan(empty(),REG,"targeted"),("replica_bound",None))
            self.assertEqual(plan(empty(),REG,"all_domains")[0],"anti_peer")


class Time(unittest.TestCase):
    table="NAME READY STATUS RESTARTS AGE\na 1/1 Running 0 10s\nb 1/1 Running 0 11s\n"
    node="Non-terminated Pods: 2\n Namespace Name CPU Requests Memory Limits Age\n n a 0 0 30s\n n b 0 0 31s\n"

    def test_shift(self):
        self.assertEqual(shared_offset(self.node,self.table,"n","new"),dict(anchors=2,offset=[18,22]))

    def test_reversal_not_causal(self):
        r=timing([82,84],[69,71],[20,24])
        self.assertEqual((r["naive_order"],r["conditional_order"],r["incident_order"]),("before","after","unknown"))

    def test_intersect_at_boundary(self):
        self.assertEqual(timing([82,84],[69,71],[15,19])["conditional_order"],"overlap")

    def test_unsupported(self):
        for source in (self.node.replace("31s","2m"),self.node.replace("n a","other a"),
                       self.node.replace("n a","n b"),self.node.replace("Age","Time")):
            self.assertIsNone(shared_offset(source,self.table,"n","new"))
        self.assertIsNone(shared_offset(self.node,self.table,"n","a"))

    def test_conflicting_offsets(self):
        r=shared_offset(self.node.replace("31s","39s"),self.table,"n","new")
        self.assertIsNone(r["offset"])
        self.assertEqual(timing([82,84],[69,71],r["offset"])["conditional_order"],"unknown")

    def test_bad_time(self):
        self.assertIsNone(gap([8,7],[0,1]))
        self.assertEqual(timing(None,[0,1],None)["incident_order"],"unknown")

    def test_no_feedback_without_pair(self):
        self.assertIsNone(feedback(None))

    def test_feedback_limits(self):
        l,s,_=setup_topology(True)
        r=feedback(topology(l,s)[0])
        self.assertIn("unresolved",r["limit"])
        self.assertNotIn("rank",r)


if __name__=="__main__":
    unittest.main()
