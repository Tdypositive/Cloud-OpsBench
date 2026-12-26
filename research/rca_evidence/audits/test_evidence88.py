"""Controls for scope, action admission, missing observations and non-ranking."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from pydantic import BaseModel
from evidence_ledger import EvidenceLedger
from evidence88 import EMPTY, agreement, annotate, discovery, feedback, plan
from replay88 import facts, pair
from test_object_trajectory import grade,item


class Schema(BaseModel):
    resource_type: str
    namespace: str
    name: str | None = None


REG={key:NS(args_schema=Schema) for key in ("GetResources","DescribeResource")}
TABLE="NAME READY STATUS RESTARTS AGE\nx 1/1 Running 0 1m"


def empty():
    l=EvidenceLedger("n")
    l.state={}
    l.evaluated=[]
    return l


def append(l,tool,raw,error=None,**args):
    l.append(NS(step_id=len(l.steps)+1,action_name=tool,action_input=args,
                observation=raw,error=error,action_type="tool"))


def coverage(raw=TABLE,alert=EMPTY,**kw):
    l=empty()
    append(l,"GetResources",raw,resource_type="pods",namespace="n",**kw)
    if alert is not None:
        append(l,"GetAlerts",alert)
    return l


def owned(name="rs",app="a",event="Normal Killing 4s kubelet Container c failed liveness probe, will be restarted"):
    l=empty()
    raw="Name: p\nNamespace: n\nControlled By: ReplicaSet/"+name+"\nEvents:\n  "+event
    append(l,"DescribeResource",raw,resource_type="pod",name="p",namespace="n")
    for cause in ["m","other"]:
        wire=dict(tool="DescribeResource",arguments=dict(name=name,resource_type="replicaset",namespace="n"),
                  basis=1,supports="Owner link holds",challenges="Owner link not shown")
        l.evaluated.append((NS(identity=cause+"@app/"+app,conditions={"B":"unknown"}),
            dict(next_check_obligations=["B"],candidate_source="observed",next_checks=[wire])))
    return l


class Guard(unittest.TestCase):
    def test_quiet(self):
        self.assertEqual(discovery(coverage(),REG)[0],"coverage")

    def test_no_assumed_absence(self):
        for status in (None,"","active","tool error"):
            self.assertIsNone(discovery(coverage(alert=status),REG))

    def test_partial_pods(self):
        for l in (coverage(TABLE+"\ntruncated"),coverage(label_selector="x=y"),
                  coverage(TABLE.replace("1/1","0/1")),coverage(TABLE.replace("Running","Pending"))):
            self.assertIsNone(discovery(l,REG))

    def test_no_repeat(self):
        l=coverage()
        append(l,"GetResources","NAME READY\nx 1/1",namespace="n",resource_type="deploy")
        self.assertIsNone(discovery(l,REG))

    def test_multiple_workloads(self):
        l=coverage()
        append(l,"GetResources","NAME READY\nx 0/1\ny 0/2",namespace="n",resource_type="deployments")
        self.assertIsNone(discovery(l,REG))

    def test_target_zero(self):
        l=coverage()
        append(l,"GetResources","NAME READY\nx 0/0",namespace="n",resource_type="deployments")
        self.assertFalse(annotate(l))

    def test_not_found_not_positive(self):
        l=empty()
        append(l,"GetResources",'No matching pods found for selector "x=y".',
               namespace="n",resource_type="pods",label_selector="x=y")
        self.assertEqual(annotate(l)[0]["code"],"empty_selector")
        self.assertFalse(feedback(l)["alternatives"])

    def test_wrong_name(self):
        l=empty()
        append(l,"GetResources",'Error from server (NotFound): pods "x" not found',
               namespace="n",resource_type="pods",name="z")
        self.assertFalse(annotate(l))

    def test_unsupported_and_wrong_scope(self):
        l=empty()
        for ns in ("other","n"):
            append(l,"CheckServiceConnectivity","Error: not supported",namespace=ns)
        self.assertEqual([(n["ref"],n["code"]) for n in annotate(l)],[(2,"unsupported")])

    def test_tie_and_conflict(self):
        for reason in ("conflict","reuse","unresolved_tie"):
            with patch("evidence88.frontier",return_value=([],reason)):
                self.assertEqual(plan(coverage(),REG,"direct"),(reason,None))

    def test_current_does_not_fall_back(self):
        with patch("evidence88.frontier",return_value=([],"no_admissible_check")):
            self.assertIsNone(plan(coverage(),REG,"current")[1])
            self.assertTrue(plan(coverage(),REG,"direct")[1])

    def test_node_direction_is_local_only(self):
        raw=("Name: node-a\nUnschedulable: true\nEvents:\n"
             "  Normal NodeSchedulable 10m kubelet Node node-a status is now: NodeSchedulable\n"
             "  Normal NodeNotSchedulable 2m kubelet Node node-a status is now: NodeNotSchedulable")
        for data,name,code in [(raw,"node-a","toward_disabled"),(raw,"node-b","node_uncertain"),
                               (raw.replace("10m","2m"),"node-a","node_uncertain"),
                               (raw.replace("10m","1s").replace("true","false"),"node-a","toward_enabled")]:
            l=empty()
            append(l,"DescribeResource",data,resource_type="nodes",name=name)
            self.assertEqual([n["code"] for n in annotate(l)],[code])
            self.assertFalse(feedback(l)["alternatives"])

    def test_ablation(self):
        with patch("evidence88.frontier",return_value=([],"no_admissible_check")):
            self.assertEqual(plan(coverage(),REG,"discovery")[0],"coverage")
            self.assertIsNone(plan(owned(),REG,"discovery")[1])
            self.assertEqual(plan(owned(),REG,"direct")[0],"shared_binding")

    def test_same_tool_history(self):
        s=dict(step_id=1,action_name="x",action_type="tool",action_input={"a":1},observation="a",error=None)
        t=dict(s,step_id=3)
        self.assertTrue(pair([s],[t])["equal"])
        for changed in (dict(t,error="err"),dict(t,observation="b"),dict(t,action_input={})):
            self.assertEqual(pair([s,s],[t,changed]),dict(common=1,equal=False,shared=[[1,1],[2,1]]))
        self.assertFalse(pair([s],[s,t])["equal"])

    def test_exchange(self):
        for name,app in [("aa","zzz"),("zzz","aa")]:
            l=owned(name,app)
            w=agreement(l,REG,"direct")
            self.assertEqual(w["arguments"]["name"],name)
            l.evaluated.reverse()
            self.assertEqual(agreement(l,REG,"direct"),w)

    def test_incomplete_and_multiple_objects(self):
        l=owned()
        l.evaluated[1][0].identity="other@app/b"
        self.assertIsNone(agreement(l,REG,"direct"))
        l.evaluated.pop()
        self.assertIsNone(agreement(l,REG,"direct"))

    def test_ambiguous_provenance(self):
        l=owned()
        l.evaluated[1][1]["next_checks"][0]["basis"]=999
        self.assertIsNone(agreement(l,REG,"direct"))

    def test_same_ref_different_goals(self):
        l=owned()
        l.evaluated[0][1]["next_checks"][0]["supports"]="A different effect"
        self.assertIsNone(agreement(l,REG,"direct"))

    def test_mixed_does_not_identify_change(self):
        l=owned(event="Warning FailedScheduling 1m default-scheduler 0/2 nodes are available: "
                      "1 node(s) were unschedulable, 1 Insufficient cpu.")
        self.assertEqual(annotate(l)[0]["code"],"mixed")
        self.assertTrue(agreement(l,REG,"focused"))
        self.assertIsNone(agreement(l,REG,"direct"))

    def test_image_without_lookup(self):
        l=owned(event="Warning Failed 1m kubelet Could not pull image")
        self.assertTrue(agreement(l,REG,"broad"))
        self.assertIsNone(agreement(l,REG,"direct"))

    def test_source_gate(self):
        l=owned()
        c,info=l.evaluated[0]
        c.conditions=dict(B="supported",M="supported",L="unknown",X="unknown")
        info["conditions"]={k:dict(verdict="supported",positive=[1]) for k in "BM"}
        self.assertEqual(len(feedback(l)["alternatives"]),1)
        info["conditions"]["B"]["positive"]=[75]
        self.assertFalse(feedback(l)["alternatives"])
        info["conditions"]["B"]["positive"]=[1]
        l.state["conflicts"]=["conflicting evidence"]
        self.assertFalse(feedback(l)["alternatives"])

    def test_one_object_one_mechanism(self):
        mixed=facts([item("app/x","other",True),item("app/y","m",True)],grade)
        self.assertTrue(mixed["rival"])
        self.assertFalse(mixed["joint"] or mixed["bm"])


if __name__=="__main__":
    unittest.main()
