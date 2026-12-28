import unittest
from cdea_stagnation import _handoff_rows, location_evidence, question_key


class LocationEvidence(unittest.TestCase):
    def setUp(self):
        self.q = dict(goal="compare", window="w", basis_refs=[1],
                      latency_scopes=["app/x"], retransmission_scopes=["node/b"],
                      placement=dict(app_nodes={"app/x":["node/a"]},basis_refs=[2,3]))
        common = dict(window="w",ref=1,baseline_comparison="validated_aggregate_baseline_current")
        self.facts = [
            dict(common,target="app/x",service_latency=[dict(quantile="p50",normal="4",current="21")]),
            dict(common,target="node/b",retransmission=dict(normal="0",current="3"))]

    def view(self, refs=frozenset({1,2,3})):
        rows = _handoff_rows([self.q], {question_key(self.q)}, refs, [], facts=self.facts)
        return location_evidence(next(iter(rows.values()), {}))

    def test_separate_origins(self):
        v = self.view()
        self.assertEqual(v["placement_refs"],[2,3])
        self.assertEqual(v["by_node"]["node/a"]["service_latency_ms"],[["app/x","p50","4","21",1]])
        self.assertEqual(v["by_node"]["node/b"]["tcp_retransmission"],[["0","3",1]])
        self.assertFalse(v["by_node"]["node/a"]["tcp_retransmission"])
        self.facts.reverse()
        self.assertEqual(self.view(),v)

    def test_visible_same_window_only(self):
        for refs in ({1,2},{1,3},{2,3}):
            self.assertIsNone(self.view(refs))
        self.facts[0]["window"]="other"
        self.assertIsNone(self.view())

    def test_no_ambiguous_placements(self):
        for nodes in ([],["node/b"],["node/a","node/b"]):
            self.q["placement"]["app_nodes"]["app/x"]=nodes
            self.assertIsNone(self.view())

    def test_no_partial_or_conflicting_comparison(self):
        self.q["placement"]["conflicting_pod_count"]=1
        self.assertIsNone(self.view())
        self.q["placement"]["conflicting_pod_count"]=0
        self.q["latency_scopes"].append("app/y")
        self.assertIsNone(self.view())
