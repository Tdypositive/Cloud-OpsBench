import unittest
from adapter import AccessLog, SnapshotAdapter, Record
from predicates import quantity, quota_events, deployment_desired, resource_rows
from semantic import Hypothesis, filter_assertions, apply_review, eligible, RULES
from agent import EvidenceAgent, canonical, choose_for
import json

class FakeSnapshot:
    system="boutique"
    app_services={"frontend"}
    log_services={"frontend"}
    connectivity_services={"frontend"}
    code_services={"frontend"}
    def __init__(self):
        self.tool_cache={"probe": "Connection failed"}
        self.raw_logs={}
    def CheckServiceConnectivity(self, service_name, port, namespace):
        try: return self.tool_cache["probe" if port==80 else "missing"]
        except KeyError: return "Connection failed"
    def GetAlerts(self):
        return "no alert data"

class PipelineTests(unittest.TestCase):
    def test_cache_provenance(self):
        a=SnapshotAdapter(FakeSnapshot(),"fixture")
        one=a.execute("CheckServiceConnectivity",{"service_name":"frontend","port":80,"namespace":"boutique"})
        two=a.execute("CheckServiceConnectivity",{"service_name":"frontend","port":81,"namespace":"boutique"})
        self.assertEqual(one.text,two.text)
        self.assertEqual(one.status,"recorded")
        self.assertEqual(two.status,"unavailable")
    def test_bad_argument(self):
        a=SnapshotAdapter(FakeSnapshot(),"fixture")
        self.assertEqual(a.execute("CheckServiceConnectivity",{"service_name":"frontend","port":"80","namespace":"boutique"}).status,"error")
    def test_quantity(self):
        self.assertEqual(quantity("500m"),quantity("0.5"))
        self.assertEqual(quantity("1Gi"),quantity("1024Mi"))
        self.assertIsNone(quantity("unknown"))
        rows=quota_events("FailedCreate exceeded quota: q, requested: requests.cpu=500m, used: requests.cpu=750m, limited: requests.cpu=1")
        self.assertEqual(len(rows),1)
        self.assertTrue(rows[0]["exceeds"])
        self.assertFalse(quota_events("exceeded quota: q, requested: pods=1, used: pods=3, limited: pods=5")[0]["exceeds"])
    def test_table(self):
        rows=resource_rows("NAME     READY   UP-TO-DATE   AVAILABLE\nfrontend  0/0     0            0")
        self.assertEqual(rows[0]["values"]["READY"],"0/0")
        self.assertEqual(deployment_desired("Replicas: 0 desired | 0 updated | 0 total")[0][0],0)
    def test_fake_citation_rejected(self):
        h=Hypothesis("deployment_zero_replicas","app/frontend",{"namespace":"boutique"})
        r=Record("o1","DescribeResource",{"resource_type":"deployment","name":"frontend","namespace":"boutique"},"case","recorded","Replicas: 1 desired")
        a={"hypothesis":h.key,"kind":"scope","name":"scope","value":True,"citations":[{"observation_id":"o1","quote":"Replicas: 0 desired"}]}
        self.assertEqual(filter_assertions([a],{h.key:h},{"o1":r}),[])
    def test_wrong_source_rejected(self):
        h=Hypothesis("missing_service_account","app/frontend",{"namespace":"boutique"})
        r=Record("o1","GetAlerts",{},"case","recorded","alert")
        a={"hypothesis":h.key,"kind":"item","name":"account_inventory","value":True,"citations":[{"observation_id":"o1","quote":"alert"}]}
        self.assertEqual(filter_assertions([a],{h.key:h},{"o1":r}),[])
    def test_conflicting_scope_blocks(self):
        h=Hypothesis("deployment_zero_replicas","app/frontend")
        h.predicates[h.mechanism+".support"]=[]
        h.predicates[h.mechanism+".link"]=[]
        h.exclusions={"hint:"+m:[] for m in RULES[h.mechanism]["competitors"]}
        self.assertFalse(eligible(h,{h.key:h}))
        h.scope_verified=True
        self.assertTrue(eligible(h,{h.key:h}))
        h.conflicts.add("workload")
        self.assertFalse(eligible(h,{h.key:h}))
    def test_online_planning_then_abstention(self):
        class ScriptAdapter:
            snapshot_id="fixture"
            catalog={"GetResources": {}}
            def validate(self,tool,args):
                if tool!="GetResources": raise ValueError("unsupported")
            def execute(self,tool,args):
                return Record("o1",tool,args,self.snapshot_id,"recorded","NAME  READY\nfrontend  0/0")
        def model(prompt):
            if "Independently audit" in prompt: return '{"accepted":[]}'
            return json.dumps({"hypotheses":[{"mechanism":"deployment_zero_replicas",
                "target":"app/frontend","citations":[{"observation_id":"question","quote":"frontend"}]}],"assertions":[]})
        result=EvidenceAgent(ScriptAdapter(),model,{"app":{"frontend"},"namespace":{"boutique"}},"boutique",max_checks=1).run("frontend unavailable")
        self.assertEqual(result["decision"],"Abstain")
        self.assertEqual(result["steps_used"],1)
        self.assertEqual(result["steps"][0]["action_name"],"GetResources")
    def test_budget_abstention(self):
        a=SnapshotAdapter(FakeSnapshot(),"fixture")
        def model(_): return '{"hypotheses":[],"assertions":[]}'
        result=EvidenceAgent(a,model,{"app":{"frontend"},"namespace":{"boutique"}},"boutique",max_checks=0).run("frontend unavailable")
        self.assertEqual(result["decision"],"Abstain")
        self.assertEqual(result["steps_used"],0)
        self.assertIsNone(result["prediction"])

if __name__=="__main__":
    unittest.main()
