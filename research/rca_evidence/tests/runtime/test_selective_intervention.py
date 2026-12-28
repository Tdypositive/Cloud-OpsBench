"""Synthetic scope checks for selective proactive acquisition and prompt rendering."""
import unittest
from types import SimpleNamespace as NS

from advisor_plan import candidate_choices
from asrs_scheduling import defer_inventory_discovery
from cdea_online_state import OnlineLedger
from cdea_prompt_context import render_cdea_context
from evidence_ledger import described_pod
from test_cdea_placement_continuation import POD, RS, cluster, fixture, step


def pending(message):
    return POD.split("nodes are available:")[0] + "nodes are available: " + message + ".\n"


UNCLASSIFIED = pending("Pod awaits an external prerequisite")


def defer(raw):
    return defer_inventory_discovery(described_pod(raw)["scheduler_events"], raw)


class SelectiveInventory(unittest.TestCase):
    def setUp(self):
        self.registry = fixture()[0].registry
        self.ledger = OnlineLedger("example")

    def add(self, kind, name, raw):
        args = dict(resource_type=kind, namespace="example", name=name)
        self.ledger.append(step(1 + len(self.ledger.entries), "DescribeResource", args, raw))

    def tools(self):
        plan = candidate_choices(self.ledger.evaluated, self.ledger, self.registry, None)
        return {c.tool for c in plan[1]} if plan else set()

    def test_unclassified_keeps_binding_without_unsupported_inventory_offer(self):
        self.add("pods", "sample-rs-p", UNCLASSIFIED)
        self.assertEqual(self.tools(), {"DescribeResource"})
        self.add("replicasets", "sample-rs", RS)
        self.assertFalse(self.tools())
        self.assertTrue(self.ledger.evaluated)
        for candidate, info in self.ledger.evaluated:
            self.assertEqual(candidate.conditions["B"], "supported")
            self.assertTrue(all(candidate.conditions[k] == "unknown" for k in "MLX"))
            self.assertEqual(info["next_checks"], [])
            self.assertEqual(set(info["native_condition_limits"]), {"M", "L"})
        self.ledger.append(step(3, "GetClusterConfiguration", {}, cluster()))
        self.assertFalse(any("defer_inventory_basis" in d for _, d in self.ledger.evaluated))

    def test_mixed_or_counted_events_remain_available(self):
        self.assertTrue(defer(UNCLASSIFIED))
        self.assertFalse(defer(POD))
        for message in ("Pod waits, 2 Insufficient cpu", "Pod waits, 2 node(s) were unschedulable",
                        "Pod has a node constraint", "4 unknown restrictions", "Pod needs 3 resources"):
            self.assertFalse(defer(pending(message)), message)
        self.add("pods", "sample-rs-p", pending("Pod waits, 2 Insufficient memory"))
        self.add("replicasets", "sample-rs", RS)
        self.assertIn("GetClusterConfiguration", self.tools())

    def test_inconsistent_events_or_selector_do_not_defer(self):
        self.assertFalse(defer(UNCLASSIFIED + POD.split("Events:\n")[1]))
        self.assertFalse(defer(UNCLASSIFIED.replace("Node-Selectors: <none>", "Node-Selectors: rack=east")))
        self.assertFalse(defer(UNCLASSIFIED.replace("Node-Selectors: <none>", "")))

    def test_preexisting_cluster_is_processed(self):
        self.ledger.append(step(1, "GetClusterConfiguration", {}, cluster()))
        self.add("pods", "sample-rs-p", UNCLASSIFIED)
        self.add("replicasets", "sample-rs", RS)
        self.assertTrue(self.ledger.evaluated)
        for _, info in self.ledger.evaluated:
            self.assertNotIn("defer_inventory_basis", info)
            self.assertEqual(info["reason"], "cordon_event_count_not_corroborated")

    def test_draft_does_not_reintroduce_unusable_inventory(self):
        from asrs_snapshot import evaluate_snapshot_candidates
        from native_stop_recovery import reachability
        from asrs_state import obligation_state
        from snapshot_read_plan import snapshot_read_plan
        from asrs_bounded import graded_decide
        self.add("pods", "sample-rs-p", UNCLASSIFIED)
        self.add("replicasets", "sample-rs", RS)
        for candidate, _ in self.ledger.evaluated:
            h = candidate.identity
            cause, target = h.split("@", 1)
            draft = dict(root_cause=cause, fault_object=target)
            ev = evaluate_snapshot_candidates(self.ledger, [draft], None, {}, observable=True)
            plan, action = snapshot_read_plan(ev, h, self.ledger, self.registry, set(), None,
                "cdea", investigate_competitors=True, include_material_rivals=True,
                multi_candidate=True, material_only=True)
            self.assertIsNone(action)
            status = obligation_state(*ev[0], plan)["conditions"]
            for axis in "ML":
                self.assertEqual(status[axis]["acquisition"], "no_validated_native_path")
            gate = graded_decide(ev, proposed=h, format_valid=True, observable=True,
                                 competition=plan["competition_gaps"])
            self.assertEqual(gate["decision"], "abstain")
            report = reachability(ev, h, self.ledger, self.registry, gate)
            self.assertEqual(report["state"], "declared_native_path_limit")

    def test_independent_scope_can_still_request_inventory(self):
        self.add("pods", "sample-rs-p", UNCLASSIFIED)
        self.add("replicasets", "sample-rs", RS)
        self.add("pods", "peer-rs-p", POD.replace("sample", "peer"))
        self.add("replicasets", "peer-rs", RS.replace("sample", "peer"))
        self.assertIn("GetClusterConfiguration", self.tools())
        for candidate, info in self.ledger.evaluated:
            if candidate.identity.endswith("@app/sample"):
                self.assertEqual(info["next_checks"], [])

    def test_guidance_requires_content_in_this_request(self):
        self.add("pods", "sample-rs-p", UNCLASSIFIED)
        engine = NS(records=[], local_evidence_context=lambda **kw: "")
        self.assertIn("CDEA mechanism-oriented", render_cdea_context(self.ledger, engine, compact=False))
        self.assertEqual(render_cdea_context(self.ledger, engine), "")
        engine.local_evidence_context = lambda **kw: "unresolved question"
        self.assertIn("unresolved question", render_cdea_context(self.ledger, engine))
        engine.local_evidence_context = lambda **kw: ""
        engine.placement_comparison_context = lambda: "joint constraint"
        self.assertIn("joint constraint", render_cdea_context(self.ledger, engine))
        self.assertEqual(self.ledger.raw(1), UNCLASSIFIED)
