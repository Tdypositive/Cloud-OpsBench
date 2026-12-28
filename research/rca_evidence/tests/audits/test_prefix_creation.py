from types import SimpleNamespace
import unittest
from pydantic import BaseModel
from prefix_creation import anchor, choose, compare, LIST, DETAIL, OWNER
from test_object_trajectory import grade, item


class Schema(BaseModel):
    namespace: str
    resource_type: str
    name: str | None = None


def sample(resource="pods", text="NAME READY STATUS RESTARTS AGE\np 1/1 Running 0 1m", **other):
    return dict(action_input=dict(namespace="n",resource_type=resource,**other),
                action_type="tool",action_name="GetResources",observation=text,step_id=1,error=None)


def offer(s,expected):
    step = SimpleNamespace(**s)
    ledger = SimpleNamespace(steps=[step],namespace="n",entries=[
        dict(step=1,tool=step.action_name,args=step.action_input,status="observed")])
    registry = {n:SimpleNamespace(args_schema=Schema) for n in ("GetResources","DescribeResource")}
    return choose(ledger,registry,expected)


def obs(pool,receipt="a"):
    return dict(pool=pool,action="list",status="observed",receipt=receipt,failed=False,quota=False)


def pair(old,new):
    return compare(dict(history=[obs([])]+old,inventory=dict(at=1,walk=new,stop="limit",
        menus=[dict(offered=False,menu=[])])),"inventory",grade)[0]


class Prefix(unittest.TestCase):
    def test_scope(self):
        self.assertEqual(anchor(sample(),"observed","n"),"inventory")
        self.assertIsNone(anchor(sample(),"observed","x"))
        self.assertIsNone(anchor(sample(),"error","n"))
        self.assertIsNone(anchor(sample(label_selector="x=y"),"observed","n"))
        self.assertIsNone(anchor(sample(text=""),"observed","n"))

    def test_empty_or_scaled_down(self):
        for ready in ("0/0","1/2","x/y"):
            self.assertIsNone(anchor(sample("deployments","NAME READY\na "+ready),"observed","n"))

    def test_list(self):
        self.assertEqual(offer(sample(),LIST)[0]["arguments"]["resource_type"],"deployments")

    def test_no_override(self):
        s = sample(text="NAME READY STATUS RESTARTS AGE\np 0/1 Pending 0 1m")
        self.assertEqual(offer(s,LIST),(None,"other_DescribeResource/pods"))

    def test_gap(self):
        s = sample("deployments","NAME READY\nservice-a 0/2")
        self.assertEqual(anchor(s,"observed","n"),"visible")
        self.assertEqual(offer(s,DETAIL)[0]["arguments"]["name"],"service-a")
        self.assertIsNone(offer(s,OWNER)[0])

    def test_current_replica(self):
        s = sample("deployments","Name: a\nNamespace: n\nReplicaFailure True FailedCreate\nNewReplicaSet: a-12 (0/1)",name="a")
        s["action_name"]="DescribeResource"
        self.assertEqual(offer(s,OWNER)[0]["arguments"]["name"],"a-12")

    def test_not_enough_history(self):
        c = pair([], [obs([item("app/x","m",True)])])
        self.assertEqual((c["shorter"],c["gain_joint"],c["new_bm"]),(1,0,1))

    def test_losses_and_duplicates(self):
        c = pair([obs([item("app/x","m",True)])], [obs([], "b")])
        self.assertEqual((c["loss_joint"],c["loss_bm"],c["future_match"]),(1,1,0))
        self.assertEqual(pair([obs([])],[obs([])])["future_match"],1)

    def test_same_candidate(self):
        c = pair([obs([])], [obs([item("app/x","z"),item("node/x","m")])])
        self.assertEqual((c["gain_obj"],c["gain_joint"]),(1,0))

    def test_multiple_signed_rivals(self):
        from prefix_delay import examine
        a = examine([item("node/q","z",True),item("app/x","m"),item("app/x","z",True)],grade)
        self.assertEqual((a["other"],a["rival_bm"],a["rival_bml"],len(a["flags"])),(2,2,2,1))
        self.assertEqual(a["flags"][0],["unknown"]*4)
