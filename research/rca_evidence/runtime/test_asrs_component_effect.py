"""Positive node/Pod effects, identity and contradictory-source regressions."""
import unittest
from types import SimpleNamespace
from evidence_ledger import EvidenceLedger
from asrs_component_effect import local_effect
from asrs_snapshot import evaluate_snapshot_candidates


class ComponentEffectTest(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger("demo")
        self.info = {}
        self.node = "worker-a"

    def append(self, tool, args, raw):
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries)+1, action_name=tool,
            action_input=args, observation=raw, error=None))

    def status(self, component="containerd", value="inactive (dead)", node=None):
        node = node or self.node
        self.append("CheckNodeServiceStatus", {"node_name":node, "service_name":component},
            f"Service: {component}\nNode: {node}\nStatus: {component}.service\n    Active: {value}\n")

    def node_read(self, component="containerd", text=None):
        ready = ("False  Fri 02 Jan 2026 12:33:59 +0800  Fri 02 Jan 2026 12:32:59 +0800  KubeletNotReady  container runtime is down"
                 if component == "containerd" else "Unknown  timestamp timestamp  NodeStatusUnknown  Kubelet stopped posting node status.")
        raw = (f"Name: {self.node}\nConditions:\n  Ready {ready}\n"
               "Non-terminated Pods: (1 in total)\n  Namespace Name CPU Requests\n"
               "  --------- ---- ------------\n  demo p 100m (1%)\nAllocated resources:\n")
        self.append("DescribeResource",{"resource_type":"nodes","name":self.node},text or raw)

    def pod(self, component="containerd", node=None, name="p", ns="demo"):
        node = node or self.node
        event = ('  Warning FailedCreatePodSandBox 62s kubelet Failed to create pod sandbox: dial unix /run/containerd/containerd.sock: connect: no such file or directory'
                 if component=="containerd" else "  Warning NodeNotReady 91s node-controller Node is not ready")
        self.append("DescribeResource",{"resource_type":"pods","name":name,"namespace":ns},
            f"Name: {name}\nNamespace: {ns}\nNode: {node}/10.0.0.1\nStatus: Pending\nEvents:\n{event}\n")

    def test_missing_evidence_has_anchored_reads(self):
        self.status()
        self.assertIsNone(local_effect(self.ledger,self.node,"containerd",self.info))
        self.assertEqual(self.info["next_checks"][0]["basis"],1)
        self.node_read()
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(m.positive,{1,2})
        self.assertEqual(l.verdict,"unknown")
        self.assertEqual(self.info["next_checks"][0]["basis"],2)
        self.assertEqual(self.info["next_checks"][0]["arguments"]["name"],"p")

    def test_exact_node_and_pod_support_both_components(self):
        for component in ("containerd","kubelet"):
            self.setUp()
            self.status(component)
            self.node_read(component)
            self.pod(component)
            m,l = local_effect(self.ledger,self.node,component,self.info)
            self.assertEqual(m.positive,{1,2})
            self.assertEqual(l.positive,{1,2,3})
            self.assertEqual(self.info["component_effect"]["pod_witnesses"],{"p":[3]})

    def test_other_node_and_unlisted_pod_never_supply_link(self):
        self.status()
        self.node_read()
        self.pod(node="worker-b")
        self.pod(name="q")
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(l.verdict,"unknown")

    def test_active_or_conflicting_status_blocks_effect(self):
        self.status()
        self.status(value="active (running)")
        self.node_read()
        self.pod()
        self.assertIsNone(local_effect(self.ledger,self.node,"containerd",self.info))

    def test_conflicting_node_read_preserved(self):
        self.status()
        self.node_read()
        self.node_read(text="Name: worker-a\nConditions:\n  Ready True timestamp timestamp KubeletReady healthy\n")
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(m.verdict,"conflict")
        self.assertEqual(l.verdict,"unknown")

    def test_conflicting_pod_read_preserved(self):
        self.status()
        self.node_read()
        self.pod()
        self.pod(node="worker-b")
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(m.verdict,"supported")
        self.assertEqual(l.verdict,"conflict")

    def test_dispatch_does_not_depend_on_archived_component_rule_catalog(self):
        from asrs_bounded import graded_decide
        self.status()
        self.node_read()
        self.pod()
        self.status("kubelet","active (running)")
        rows = evaluate_snapshot_candidates(self.ledger, [], None, {})
        self.assertEqual(len(rows),2)
        result = graded_decide(rows, proposed="containerd_unavailable@node/worker-a",
            format_valid=True, remaining_tools=0, remaining_models=0)
        self.assertEqual(result["terminal_status"],"provisionally_resolved")
        self.assertEqual(result["decision"],"abstain")
        self.assertEqual(result["conditions"]["containerd_unavailable@node/worker-a"],
                         dict(B="supported",M="supported",L="supported",X="unknown"))
        self.assertIsNone(result["bounded_certificate"])

    def test_stopped_status_generates_observed_proposals_without_labels(self):
        from asrs_snapshot import observed_proposals
        self.status()
        props = observed_proposals(self.ledger)
        self.assertEqual({(p["root_cause"],p["fault_object"]) for p in props},
            {("containerd_unavailable","node/worker-a"),("kubelet_unavailable","node/worker-a")})


if __name__ == "__main__":
    unittest.main()
