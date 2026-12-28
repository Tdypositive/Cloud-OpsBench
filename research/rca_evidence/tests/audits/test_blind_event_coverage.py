"""Synthetic development census tests. No labels, archive, model or benchmark."""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from blind_event_coverage import (event_body, groups, inspect, names, status, summarize,
                                  trace_prefix, visible_nodes, dump)
from test_blind_event_attribution import YES, NO


def raw(lines, state="true"):
    return f"Name: n.1\nUnschedulable: {state}\nEvents:\n" + "".join(lines)


def cluster(*nodes):
    return dump(dict(node_count=len(nodes), nodes=[dict(name=n, labels={}, taints=[]) for n in nodes]))


def journal():
    return SimpleNamespace(entries=[dict(tool="GetClusterConfiguration", status="observed", step=1, args={})],
                           raw=lambda step: cluster("n.1", "n.2"))


class Census(unittest.TestCase):
    def test_direction_and_disagreement(self):
        self.assertEqual(status(raw([NO, YES]), "n.1"), "toward_disabled")
        self.assertEqual(status(raw([NO, YES], "false"), "n.1"), "state_conflict")
        self.assertEqual(status(raw([NO.replace("4m", "60m"), YES], "false"), "n.1"), "toward_enabled")
        self.assertEqual(status(raw([NO.replace("4m", "21m"), YES]), "n.1"), "order_unknown")

    def test_no_pair_and_missing(self):
        self.assertEqual(status(raw([YES]), "n.1"), "single")
        self.assertEqual(status(raw([]), "n.1"), "empty")
        self.assertEqual(status(raw([YES, NO]), "nX1"), "identity_unverified")
        self.assertEqual(status("Error: not available", "n.1"), "unavailable")
        self.assertEqual(status(raw([YES, YES, NO]), "n.1"), "ambiguous_event")

    def test_inventory_object_matches_serialized_history(self):
        wire = cluster("q", "n")
        self.assertEqual(names(json.loads(wire)), ("n", "q"))
        self.assertEqual(names(wire), names(json.loads(wire)))
        self.assertFalse(names({"node_count": 1, "nodes": []}))

    def test_no_future_or_duplicate_nodes(self):
        self.assertFalse(names(cluster("x", "x")))
        ledger = journal()
        ledger.entries.append(dict(tool="DescribeResource", status="error",
                                   args=dict(name="n.2", resource_type="node")))
        self.assertEqual(visible_nodes(ledger), ("available", ["n.1"]))
        ledger.entries.append(dict(ledger.entries[0], step=3))
        ledger.raw = lambda step: cluster("n.1") if step == 3 else cluster("n.2")
        self.assertEqual(visible_nodes(ledger), ("inventory_unbound", []))

    def test_first_draft_only(self):
        a = dict(action_type="tool")
        submit = dict(action_type="submit", action_input={"top_3_predictions": ["h"]})
        self.assertEqual(trace_prefix([a, submit, a, submit]), ([a], ["h"]))
        self.assertEqual(trace_prefix([a]), ([a], None))

    def test_event_packet(self):
        b = dict(question="why", observations=[], candidates=[])
        for lines, label in [([YES], "single"), ([], "empty"), ([NO, YES], "toward_disabled")]:
            packet, _ = event_body(b, "n.1", raw(lines), label)
            self.assertEqual(len(packet["observations"][0]["spans"]), len(lines)+1)
            self.assertFalse(b["observations"])

    def test_no_scope_negative_control(self):
        ledger = journal()
        ledger.evaluated = []
        ledger.entries.append(dict(tool="DescribeResource", status="observed", step=2,
                                   args=dict(name="n.2", resource_type="nodes")))
        outcomes = []
        draft = [dict(fault_object="o", root_cause=k) for k in ("a", "b")]
        with patch("blind_event_coverage.gap.packet_view", return_value=({"observations": []}, 0)):
            inspect(ledger, {}, "why", draft, {"decision": "accept"},
                    {"n.1": ("empty", raw([]))}, lambda b: None,
                    lambda k, v, *args: outcomes.append((k, v)))
        self.assertIn(("wide_cells", "no_scope/empty"), outcomes)
        self.assertNotIn(("gate", "offered"), outcomes)

    def test_clustered_denominators(self):
        self.assertEqual(groups({"x": list("aabc")}, dict(a="m", b="m", c="n")), {"x": [4, 3, 2, 2]})
        rows = [["cohort", "panel", ["a"], None], ["cohort", "outside", ["b"], None],
                ["original", "single", ["a"], "1"], ["first_wide_cells", "joint/single", ["a"], "1"],
                ["first_wide_cells", "no_scope/single", ["b"], "2"]]
        labels = {("a",): "x", ("b",): "y"}
        result = summarize(rows, labels)
        self.assertEqual(result["outside_first_wide_cells"], {"no_scope/single": [1, 1, 1, 1]})
        self.assertEqual(result["overlap"]["first_wide_cells"], 1)


if __name__ == "__main__":
    unittest.main()
