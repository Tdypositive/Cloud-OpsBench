"""Scope and positive-observation guards for proactive component discovery."""
import unittest
from types import SimpleNamespace
from pydantic import BaseModel
import test_asrs_component_effect
from cdea_component_discovery import component_discovery
from advisor_plan import candidate_choices
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_bounded import graded_decide
from cdea import advice_decision


class Describe(BaseModel):
    resource_type: str
    name: str
    namespace: str | None = None


class Service(BaseModel):
    node_name: str
    service_name: str


class ComponentDiscoveryTest(unittest.TestCase):
    def setUp(self):
        self.f=test_asrs_component_effect.ComponentEffectTest()
        self.f.setUp()
        self.registry={"DescribeResource":SimpleNamespace(args_schema=Describe),
                       "CheckNodeServiceStatus":SimpleNamespace(args_schema=Service)}

    def offers(self,remaining=50):
        return component_discovery(self.f.ledger,self.registry,remaining)

    def test_pod_then_node_then_exact_service_then_peer(self):
        for service,peer in (("containerd","kubelet"),("kubelet","containerd")):
            self.setUp()
            self.f.pod(service)
            self.assertEqual(self.offers(0),self.offers())
            ((check,refs),)=self.offers()
            self.assertEqual(check.arguments,{"resource_type":"nodes","name":self.f.node})
            self.assertEqual(refs,{1})
            self.f.node_read(service)
            ((check,refs),)=self.offers()
            self.assertEqual(check.arguments,{"node_name":self.f.node,"service_name":service})
            self.assertEqual(refs,{1,2})
            rows=evaluate_snapshot_candidates(self.f.ledger,[],None,{})
            question,checks,_=candidate_choices(rows,self.f.ledger,self.registry,50)
            self.assertIn(check.signature,[c.signature for c in checks])
            plan=advice_decision(question,checks,50)
            self.assertEqual(plan["verified_slots"],[])
            self.f.status(service)
            self.assertEqual(self.offers(),[])
            rows=evaluate_snapshot_candidates(self.f.ledger,[],None,{})
            question,checks,_=candidate_choices(rows,self.f.ledger,self.registry,50)
            self.assertEqual(checks[0].arguments,{"node_name":self.f.node,"service_name":peer})
            self.f.status(peer,"active (running)")
            rows=evaluate_snapshot_candidates(self.f.ledger,[],None,{})
            gate=graded_decide(rows,proposed=service+"_unavailable@node/"+self.f.node,
                              format_valid=True,remaining_tools=0,remaining_models=0)
            self.assertEqual(gate["decision"],"accept")
            self.assertEqual(gate["conditions"][gate["proposed"]]["X"],"unknown")

    def test_no_effect_no_service_or_failed_node_no_retry(self):
        self.f.node_read()
        self.assertEqual(self.offers(),[])
        self.f.pod(node="worker-b")
        self.f.append("DescribeResource",{"resource_type":"nodes","name":"worker-b"},"Connection failed")
        self.assertEqual(self.offers(),[])
        self.setUp()
        self.f.pod()
        self.f.node_read(text="Name: worker-a\nConditions:\n  Ready True timestamp timestamp KubeletReady healthy\n")
        self.assertEqual(self.offers(),[])

    def test_conflicting_and_unlisted_pod_no_service(self):
        self.f.pod()
        self.f.pod(node="worker-b")
        self.assertEqual(self.offers(),[])
        self.setUp()
        self.f.pod(name="unlisted")
        self.f.node_read()
        self.assertEqual(self.offers(),[])

    def test_prior_service_failure_not_repeated(self):
        self.f.pod()
        self.f.node_read()
        self.f.append("CheckNodeServiceStatus",{"node_name":self.f.node,"service_name":"containerd"},"Connection failed")
        self.assertEqual(self.offers(),[])


if __name__=="__main__":
    unittest.main()
