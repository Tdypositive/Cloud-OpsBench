from types import SimpleNamespace as NS
from unittest import TestCase

from forecast103 import forecast


def sample(name="set-a", ns="space", source="unit-0"):
    args = dict(namespace=ns, resource_type="pod", name=source)
    e = dict(step=1, tool="DescribeResource", args=args, status="observed", error=None)
    obs = f"Name: {source}\nNamespace: {ns}\nControlled By: ReplicaSet/{name}\n"
    pod = dict(name=source, owner="ReplicaSet/"+name)
    w = dict(basis=1, tool="DescribeResource",
             arguments=dict(namespace=ns, resource_type="replicaset", name=name))
    a = dict(request=2,reason="offer",packet=dict(check=w, refs=[1]))
    info = dict(candidate_source="observed",next_check_obligations=["B"],next_checks=[w])
    l = NS(namespace=ns, entries=[e], raw=lambda i:obs, state={}, facts=lambda k:[(1,pod)],
           evaluated=[(NS(identity=x,conditions={"B":"unknown"}),info) for x in ("x","y")])
    return l,a


def table(ready):
    l,a=sample()
    l.entries[0].update(tool="GetResources",args=dict(namespace=l.namespace,resource_type="deployments"))
    l.raw=lambda i:"NAME READY AGE\nunit "+ready+" 2d"
    a["packet"]["check"]["arguments"].update(resource_type="deployment",name="unit")
    return l,a


class Forecast(TestCase):
    def test_rename_permute(self):
        l,a=sample("different","new","other")
        l.evaluated.reverse()
        self.assertEqual(forecast(l,a),forecast(*sample()))
        self.assertTrue(forecast(l,a)["shared"])
        self.assertEqual(forecast(l,a)["next_kind"],"deployments")

    def test_duplicate_candidate(self):
        l,a=sample()
        l.evaluated[1]=l.evaluated[0]
        self.assertFalse(forecast(l,a)["shared"])

    def test_unrelated_owner(self):
        l,a=sample()
        a["packet"]["check"]["arguments"]["name"]="other"
        self.assertIsNone(forecast(l,a)["relation"])

    def test_unknown_scope(self):
        l,a=sample()
        l.entries[0]["args"]["namespace"]="outside"
        self.assertIsNone(forecast(l,a)["relation"])

    def test_conflict_or_failed(self):
        l,a=sample()
        l.state["conflicts"]=[1]
        self.assertIsNone(forecast(l,a)["relation"])
        l.state.clear()
        l.entries[0]["error"]="timeout"
        self.assertIsNone(forecast(l,a)["relation"])

    def test_future_receipt(self):
        l,a=sample()
        a["request"]=1
        self.assertIsNone(forecast(l,a)["relation"])

    def test_repeat(self):
        l,a=sample()
        a["reason"]="carry"
        self.assertIsNone(forecast(l,a))

    def test_deficit(self):
        self.assertEqual(forecast(*table("1/2"))["next_kind"],"replicasets")
        for value in ("1/1","0/0","?","0/1\nunit 0/1"):
            self.assertIsNone(forecast(*table(value))["relation"])

    def test_filtered_table(self):
        l,a=table("0/1")
        l.entries[0]["args"]["label_selector"]="x=y"
        self.assertIsNone(forecast(l,a)["relation"])

    def test_inventory(self):
        l,a=sample()
        l.entries[0].update(tool="GetResources",args=dict(namespace=l.namespace,resource_type="pods"))
        l.raw=lambda i:"NAME READY STATUS RESTARTS AGE\nworker 1/1 Running 0 1m"
        a["packet"]["check"].update(tool="GetResources",arguments=dict(namespace=l.namespace,resource_type="deployments"))
        self.assertEqual(forecast(l,a)["relation"],"inventory")
        l.raw=lambda i:"NAME READY STATUS RESTARTS AGE\nworker 0/1 Pending 0 1m"
        self.assertIsNone(forecast(l,a)["relation"])
