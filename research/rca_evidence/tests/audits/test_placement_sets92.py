"""Controls for local evidence, competing explanations, and optional reads."""
from itertools import product, permutations
import unittest
from unittest.mock import patch

from controls92 import C, S, T, oracle, synthetic
from placement_sets92 import allocation, compare, labels, owner_plan, packet, template_labels
from test_evidence88 import empty, append, REG


class Sets(unittest.TestCase):
    def test_each_single(self):
        for k in ("x","y","z"):
            r=compare([1,2],{j:{1,2} if j==k else set() for j in ("x","y","z")})
            self.assertEqual(r["minimal"],[[k]])
            self.assertEqual(r["alone"][k],2)

    def test_joint_not_separate(self):
        r=compare([1,2],{"x":{1,2},"y":{1,2}})
        self.assertEqual(r["minimal"],[["x","y"]])
        self.assertEqual(r["alone"],{"x":0,"y":0})

    def test_all_inclusion_minimal(self):
        r=compare([1,2,3],{"x":{1,3},"y":{2,3},"z":{2}})
        self.assertEqual(r["minimal"],[["x"],["y","z"]])

    def test_clear_node(self):
        self.assertIsNone(compare([1,2],{"x":{1}}))

    def test_bad_domain(self):
        for nodes,v in (([],[]),([1,1],[1]),([1],[2]),([1],None),([1],[1,1])):
            self.assertIsNone(compare(nodes,{"x":v}))

    def test_independent_matching_oracle(self):
        for masks in product(range(1,8),repeat=3):
            edges=[{k for k in (1,2,4) if mask&k} for mask in masks]
            for counts in ({1:1,2:1,4:1},{1:2,4:1},{2:3}):
                req=[k for k,n in counts.items() for _ in range(n)]
                possible=any(all(k in e for k,e in zip(p,edges)) for p in permutations(req))
                self.assertEqual(allocation(edges,counts),possible)

    def test_counts_cannot_name_nodes(self):
        self.assertFalse(allocation([{1,2},{3},{3}],{1:1,2:1,3:1}))
        self.assertFalse(allocation([{1},{1}],{1:1}))
        self.assertTrue(allocation([{1,2},{2}],{1:1,2:1}))


class Evidence(unittest.TestCase):
    def fixture(self,bits=(C,S,S,S),reported=None,**kw):
        return synthetic(empty(),bits,reported or bits,**kw)

    def test_same_counts_opposite_outcome(self):
        original=packet(self.fixture())
        other=packet(self.fixture([C|S,S,S,S],[C,S,S,S]))
        self.assertEqual(original["alone"]["cordon"],1)
        self.assertEqual(other["alone"]["cordon"],0)
        self.assertEqual(other["minimal"],[["selector"]])

    def test_three_types(self):
        for bits in ((C,T,S,S),(S,T,S,T),(T,T,T,T),(S,S,S,S),(C,C,C,C)):
            r=packet(self.fixture(bits))
            for k,v in oracle(bits).items():
                self.assertEqual(r[k],v)

    def test_negative_controls(self):
        for defect in ("unknown","missing","tolerated","duplicate","opposite","owner","key","not_ready"):
            self.assertIsNone(packet(self.fixture([C,T,S,S],defect=defect)))

    def test_ambiguous_pod(self):
        l=self.fixture()
        append(l,"DescribeResource",l.raw(1).replace("Name: pending","Name: other"),
               resource_type="pod",namespace="n",name="other")
        self.assertIsNone(packet(l))

    def test_conflict(self):
        l=self.fixture()
        l.state["conflicting_pods"]=["pending"]
        self.assertIsNone(packet(l))

    def test_extra_cluster(self):
        l=self.fixture()
        append(l,"GetClusterConfiguration",l.raw(2))
        self.assertIsNone(packet(l))

    def test_multiline_template(self):
        raw="  Node-Selectors: a=b\n                  c=d\n  Tolerations: <none>\n"
        self.assertEqual(template_labels(raw),{"a":"b","c":"d"})
        self.assertIsNone(template_labels(raw+raw))
        self.assertIsNone(template_labels(raw.replace("c=d","a=z")))
        self.assertIsNone(labels("Node-Selectors: a=b=c\n"))

    def test_bound_and_duplicate(self):
        l=self.fixture()
        self.assertEqual(packet(l,True)["scope"],"owner_bound")
        self.assertIsNone(owner_plan(l,REG,"all"))
        append(l,"DescribeResource",l.raw(3).replace("Deployment/first","Deployment/second"),
               resource_type="replicaset",name="r",namespace="n")
        self.assertIsNone(packet(l))
        self.assertIsNone(owner_plan(l,REG,"all"))

    def test_local_does_not_claim_owner(self):
        l=self.fixture()
        l.entries=l.entries[:2]
        l.steps=l.steps[:2]
        self.assertIsNone(packet(l,True))
        self.assertEqual(packet(l)["scope"],"pod_only")
        self.assertEqual(packet(l)["refs"],[1,2])
        with patch("placement_sets92.description",return_value="proposal"):
            self.assertEqual(owner_plan(l,REG,"multiple"),"proposal")

    def test_multiple_guard(self):
        l=self.fixture([T]*4)
        l.entries=l.entries[:2]
        l.steps=l.steps[:2]
        with patch("placement_sets92.description",return_value="proposal"):
            self.assertEqual(owner_plan(l,REG,"all"),"proposal")
            self.assertIsNone(owner_plan(l,REG,"multiple"))
        with self.assertRaises(ValueError):
            owner_plan(l,REG,"unknown")

    def test_no_ranking(self):
        r=packet(self.fixture())
        self.assertEqual(set(r),{"refs","pod_step","scope","nodes","blocked","alone","minimal","limit"})
        self.assertIn("unresolved",r["limit"])
