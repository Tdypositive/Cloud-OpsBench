"""Grounded workload discovery is acquisition, not a positive identity finding."""
import unittest
from types import SimpleNamespace
from pydantic import BaseModel

import test_asrs_workload
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_bounded import graded_decide
from snapshot_read_plan import snapshot_read_plan
from asrs_workload import PROTOCOL


class ListArgs(BaseModel):
    resource_type: str
    namespace: str


class DescribeArgs(ListArgs):
    name: str


class BindingRecoveryTest(unittest.TestCase):
    def setUp(self):
        self.f = test_asrs_workload.WorkloadTest()
        self.f.setUp()
        self.ledger = self.f.ledger
        self.proposed = PROTOCOL + "@app/app"
        self.registry = {"DescribeResource": SimpleNamespace(args_schema=DescribeArgs),
                         "GetResources": SimpleNamespace(args_schema=ListArgs)}

    def inventory(self, kind, raw, namespace="demo"):
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries)+1,
            action_name="GetResources",action_input={"resource_type":kind,"namespace":namespace},
            observation=raw,error=None))

    def rows(self):
        return evaluate_snapshot_candidates(self.ledger,
            [{"root_cause":PROTOCOL,"fault_object":"app/app"}],None,{})

    def plan(self, graded=True, remaining=8):
        return snapshot_read_plan(self.rows(),self.proposed,self.ledger,self.registry,(),remaining,"cdea",
            investigate_competitors=graded,include_material_rivals=graded)

    def assert_read(self, tool, **args):
        plan, action = self.plan()
        self.assertEqual(action,{"tool":tool,"arguments":args})
        self.assertEqual(self.rows()[0][0].conditions["B"],"unknown")

    def test_progression_from_exact_inventory_to_bound_service(self):
        self.inventory("deployments","NAME READY UP-TO-DATE AVAILABLE AGE\napp 1/1 1 1 2d\n")
        self.assert_read("DescribeResource",resource_type="deployments",namespace="demo",name="app")
        self.assertIsNone(self.plan(graded=False)[1])
        self.assertEqual(self.plan(remaining=0), self.plan())
        self.f.append("deployments","app","Name: app\nNamespace: demo\nNewReplicaSet: app-rs (1/1 replicas created)\n")
        self.assert_read("GetResources",resource_type="pods",namespace="demo")
        self.inventory("pods","NAME READY STATUS RESTARTS AGE\napp-rs-p 1/1 Running 0 2d\nother-rs-p 1/1 Running 0 2d\n")
        self.assert_read("DescribeResource",resource_type="pods",namespace="demo",name="app-rs-p")
        self.f.append("pods","app-rs-p",self.f.running)
        self.assert_read("DescribeResource",resource_type="replicasets",namespace="demo",name="app-rs")
        self.f.append("replicasets","app-rs","Name: app-rs\nNamespace: demo\nControlled By: Deployment/app\n")
        self.f.service(proto="UDP")
        result = graded_decide(self.rows(),proposed=self.proposed,format_valid=True,
                               remaining_tools=0,remaining_models=0)
        self.assertEqual(result["decision"],"accept")
        self.assertEqual(result["conditions"][self.proposed]["X"],"unknown")

    def test_no_identity_anchor_no_action(self):
        self.assertIsNone(self.plan()[1])
        self.inventory("deployments","NAME READY UP-TO-DATE AVAILABLE AGE\napp 1/1 1 1 2d\n",namespace="other")
        self.assertIsNone(self.plan()[1])

    def test_ambiguous_inventory_or_missing_observation_cannot_bind(self):
        for raw in ("NAME READY STATUS RESTARTS AGE\napp-rs-p 1/1 Running 0 2d\napp-rs-q 1/1 Running 0 2d\n",
                    "No resources found","NAME READY STATUS RESTARTS AGE\nother-rs-p 1/1 Running 0 2d\n"):
            with self.subTest(raw=raw):
                self.setUp()
                self.f.append("deployments","app","Name: app\nNamespace: demo\nNewReplicaSet: app-rs (1/1 replicas created)\n")
                self.inventory("pods",raw)
                self.assertIsNone(self.plan()[1])
                self.assertEqual(self.rows()[0][0].conditions["B"],"unknown")

    def test_prefix_does_not_prove_active_owner(self):
        self.f.append("deployments","app","Name: app\nNamespace: demo\nNewReplicaSet: app-rs (1/1 replicas created)\n")
        self.inventory("pods","NAME READY STATUS RESTARTS AGE\napp-rs-p 1/1 Running 0 2d\n")
        self.f.append("pods","app-rs-p",self.f.running.replace("ReplicaSet/app-rs","ReplicaSet/other-rs"))
        self.f.append("replicasets","other-rs","Name: other-rs\nNamespace: demo\nControlled By: Deployment/other\n")
        self.f.service(proto="UDP")
        self.assertEqual(self.rows()[0][0].conditions["B"],"unknown")
        self.assertIsNone(self.plan()[1])


if __name__ == "__main__":
    unittest.main()
