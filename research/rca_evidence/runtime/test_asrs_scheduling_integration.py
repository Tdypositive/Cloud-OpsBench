"""Standalone scheduling ledger tests, using synthetic observations, not labels."""
import json
import unittest
from types import SimpleNamespace

from evidence_ledger import EvidenceLedger
from asrs_scheduling import scheduling_conditions, CORDON, SELECTOR, TAINT, ANTI, CPU
from asrs_decision import decide


class SchedulingIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger("demo")

    def append(self, tool, args, raw):
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries) + 1,
            action_name=tool, action_input=args, observation=raw, error=None))

    def describe(self, kind, name, raw):
        self.append("DescribeResource", {"resource_type": kind, "name": name, "namespace": "demo"}, raw)

    def pending(self, reason, *, selector="pool=fast", requests=""):
        self.describe("pods", "app-rs-p", "Name: app-rs-p\nNamespace: demo\nLabels: app=app\n"
            "Controlled By: ReplicaSet/app-rs\nStatus: Pending\nNode: <none>\n"
            "Containers:\n  server:\n" + requests + "Node-Selectors: " + selector + "\nTolerations: <none>\nEvents:\n"
            "Warning FailedScheduling 10s default-scheduler " + reason + "\n")
        self.describe("replicasets", "app-rs", "Name: app-rs\nNamespace: demo\nControlled By: Deployment/app\n")

    def cluster(self, *nodes):
        self.append("GetClusterConfiguration", {}, json.dumps({"node_count": len(nodes), "nodes": nodes}))

    @staticmethod
    def node(name, pool, taints=(), cpu="4"):
        return {"name": name, "labels": {"pool": pool, "zone": "east"},
                "status": "Ready", "taints": list(taints), "allocatable": {"cpu": cpu}}

    def evaluate(self, cause):
        return scheduling_conditions(self.ledger, {"root_cause": cause, "fault_object": "app/app"})

    def test_pending_pod_exposes_two_independent_advisor_reads(self):
        self.pending("0/2 nodes are available: 2 node(s) didn't match Pod's node affinity/selector.")
        # Keep only the actual Pending Pod observation before owner binding.
        pod = self.ledger.steps[0]
        self.ledger = EvidenceLedger("demo")
        self.ledger.append(pod)
        candidate, info = self.evaluate(SELECTOR)
        self.assertEqual(candidate.conditions, dict(B="unknown", M="unknown", L="unknown", X="unknown"))
        self.assertEqual([c["tool"] for c in info["next_checks"]], ["DescribeResource"])
        self.assertEqual([c["tool"] for c in info["advisor_read_batch"]],
                         ["DescribeResource", "GetClusterConfiguration"])
        self.assertEqual({c["basis"] for c in info["advisor_read_batch"]}, {1})
        self.cluster(self.node("a", "slow"), self.node("b", "slow"))
        _, after = self.evaluate(SELECTOR)
        self.assertNotIn("advisor_read_batch", after)
        self.assertEqual([c["tool"] for c in after["next_checks"]], ["DescribeResource"])

    def test_partial_selector_cannot_refute_cordon(self):
        from cdea_quiet_placement import PlacementLedger
        self.ledger = PlacementLedger("demo")
        self.pending("0/2 nodes are available: 1 node(s) were unschedulable, "
                     "1 node(s) didn't match Pod's node affinity/selector.")
        self.cluster(self.node("a", "slow"),
                     self.node("b", "fast", ["node.kubernetes.io/unschedulable:NoSchedule"]))
        for cause in (SELECTOR, CORDON):
            candidate, info = self.evaluate(cause)
            self.assertEqual(candidate.conditions, dict(B="supported", M="supported", L="unknown", X="unknown"))
            self.assertEqual(info["displayed_removal_witnesses"], {CORDON:["b"], SELECTOR:["a"], TAINT:[]})
            self.assertNotIn("bounded_discrimination", info)

    def test_taint_only_on_remaining_nodes_is_conditional(self):
        from cdea_quiet_placement import PlacementLedger
        self.ledger = PlacementLedger("demo")
        self.pending("0/2 nodes are available: 1 node(s) were unschedulable, "
                     "1 node(s) had untolerated taint {compute: reserved}.")
        self.cluster(self.node("a", "fast", ["compute=reserved:NoSchedule"]),
                     self.node("b", "fast", ["node.kubernetes.io/unschedulable:NoSchedule"]))
        self.assertEqual(self.evaluate(TAINT)[0].conditions["L"], "unknown")
        self.assertEqual(self.evaluate(CORDON)[0].conditions["X"], "unknown")

    def test_selector_also_blocks_disabled_node(self):
        from cdea_quiet_placement import PlacementLedger
        self.ledger = PlacementLedger("demo")
        self.pending("0/2 nodes are available: 1 node(s) were unschedulable, "
                     "1 node(s) didn't match Pod's node affinity/selector.")
        self.cluster(self.node("a", "slow"),
                     self.node("b", "slow", ["node.kubernetes.io/unschedulable:NoSchedule"]))
        candidate, info = self.evaluate(SELECTOR)
        self.assertEqual(candidate.conditions["L"], "supported")
        self.assertEqual(info["displayed_removal_witnesses"][CORDON], [])

    def test_single_selector_witness_remains_local(self):
        self.pending("0/2 nodes are available: 2 node(s) didn't match Pod's node affinity/selector.")
        self.cluster(self.node("a", "slow"), self.node("b", "slow"))
        candidate, info = self.evaluate(SELECTOR)
        self.assertEqual(candidate.conditions, dict(B="supported", M="supported", L="supported", X="unknown"))
        self.assertEqual(info["placement_sets"]["minimal_observed_covers"], [[SELECTOR]])
        self.assertEqual(candidate.linkage.positive, {1, 2, 3})
        self.assertEqual(decide([candidate], scope="snapshot", proposed=candidate.identity, format_valid=True,
                               remaining_tools=0, remaining_models=0)["decision"], "abstain")

    def test_captured_taint_clearance_does_not_prove_attempt_exclusion(self):
        self.pending("0/2 nodes are available: 2 node(s) didn't match Pod's node affinity/selector.")
        self.cluster(self.node("a", "slow"), self.node("b", "slow"))
        candidate, info = self.evaluate(TAINT)
        witness = info["capture_counterwitness"]
        self.assertEqual(witness["refs"], [1, 2, 3])
        self.assertEqual(witness["nodes"], ["a", "b"])
        self.assertEqual(witness["limit"], "not_attempt_bound")
        self.assertEqual(candidate.conditions["M"], "unknown")
        self.assertEqual(candidate.conditions["X"], "refuted")

    def test_blocked_node_prevents_whole_domain_counterwitness(self):
        self.pending("0/2 nodes are available: 2 node(s) didn't match Pod's node affinity/selector.")
        self.cluster(self.node("a", "slow", ["compute=reserved:NoSchedule"]), self.node("b", "slow"))
        _, info = self.evaluate(TAINT)
        self.assertNotIn("capture_counterwitness", info)

    def test_joint_blockers_do_not_certify_either_single_cause(self):
        self.pending("0/3 nodes are available: 2 node(s) didn't match Pod's node affinity/selector, "
                     "1 node(s) had untolerated taint {compute: reserved}.")
        self.cluster(self.node("a", "slow"), self.node("b", "slow"),
                     self.node("c", "fast", ["compute=reserved:NoSchedule"]))
        for cause in (SELECTOR, TAINT):
            candidate, info = self.evaluate(cause)
            self.assertEqual(candidate.conditions, dict(B="supported", M="supported", L="unknown", X="unknown"))
            self.assertEqual(info["placement_sets"]["minimal_observed_covers"], [[SELECTOR, TAINT]])
            self.assertTrue(info["placement_sets"]["joint_cover_only"])
            self.assertEqual(info["link_limit"], "joint_or_ambiguous_placement_blockers")

    def test_overlapping_scheduler_counts_do_not_fill_uncovered_node(self):
        self.pending("0/3 nodes are available: 2 node(s) didn't match Pod's node affinity/selector, "
                     "1 node(s) had untolerated taint {compute: reserved}.")
        self.cluster(self.node("a", "slow", ["compute=reserved:NoSchedule"]),
                     self.node("b", "slow"), self.node("c", "fast"))
        candidate, info = self.evaluate(SELECTOR)
        self.assertEqual(candidate.linkage.verdict, "unknown")
        self.assertEqual(info["placement_sets"]["minimal_observed_covers"], [])
        self.assertEqual(info["placement_sets"]["uncovered_nodes"], ["c"])

    def test_template_anti_affinity_witness_is_not_effective_pod_link(self):
        self.pending("0/2 nodes are available: 2 node(s) didn't match pod anti-affinity rules.", selector="<none>")
        self.cluster(self.node("a", "fast"), self.node("b", "fast"))
        self.describe("deployments", "app", "Name: app\nNamespace: demo\nNewReplicaSet: app-rs (1/1 replicas created)\n")
        self.append("GetAppYAML", {"app_name": "app"}, """kind: Deployment
metadata:
  name: app
  namespace: demo
spec:
  template:
    spec:
      affinity:
        podAntiAffinity:
          requiredDuringSchedulingIgnoredDuringExecution:
          - topologyKey: zone
            labelSelector:
              matchLabels:
                app: peer
""")
        self.describe("pods", "peer-rs-p", "Name: peer-rs-p\nNamespace: demo\nLabels: app=peer\nStatus: Running\nNode: a/10.0.0.1\n")
        candidate, info = self.evaluate(ANTI)
        self.assertEqual(candidate.conditions, dict(B="supported", M="supported", L="unknown", X="unknown"))
        self.assertEqual(info["anti_affinity_witness_refs"], {"a": [6], "b": [6]})
        self.assertEqual(candidate.mechanism.positive, {1, 2, 3, 4, 5, 6})
        self.assertEqual(info["placement_sets"]["minimal_observed_covers"], [])

    def test_cpu_required_read_set_bound_to_observed_nodes(self):
        self.pending("0/2 nodes are available: 2 Insufficient cpu.", selector="<none>",
                     requests="    Requests:\n      cpu: 3\n")
        self.cluster(self.node("a", "fast"), self.node("b", "fast"))
        candidate, info = self.evaluate(CPU)
        self.assertEqual(candidate.linkage.verdict, "unknown")
        self.assertTrue(info["all_next_checks_required"])
        self.assertEqual([check["arguments"]["name"] for check in info["next_checks"]], ["a", "b"])
        self.assertEqual({check["basis"] for check in info["next_checks"]}, {3})
        for node in ("a", "b"):
            self.describe("nodes", node, f"Name: {node}\nLabels: pool=fast\n        zone=east\n"
                          "Taints: <none>\nUnschedulable: false\nAllocatable:\n  cpu: 4\n"
                          "Allocated resources:\n  Resource Requests Limits\n  cpu 2 (50%) 0 (0%)\nEvents: <none>\n")
        candidate, info = self.evaluate(CPU)
        self.assertEqual(candidate.conditions, dict(B="supported", M="supported", L="supported", X="unknown"))
        self.assertEqual(candidate.linkage.positive, {1, 2, 3, 4, 5})
        self.assertEqual(info["next_checks"], [])


if __name__ == "__main__":
    unittest.main()
