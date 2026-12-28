import unittest

from asrs_placement_sets import minimal_covers, placement_summary, selector_matches, anti_affinity_witnesses


class PlacementSetsTest(unittest.TestCase):
    def test_joint_cover_is_not_single_cause(self):
        result = placement_summary({"a", "b", "c"}, {"selector": {"a", "b"}, "taint": {"c"}})
        self.assertEqual(result["minimal_observed_covers"], [["selector", "taint"]])
        self.assertTrue(result["joint_cover_only"])
        self.assertEqual(result["exclusive_witness_nodes"], {"selector": ["a", "b"], "taint": ["c"]})

    def test_overlapping_counts_cannot_establish_cover(self):
        result = placement_summary({"a", "b", "c"}, {"cpu": {"a", "b"}, "taint": {"b"}})
        self.assertEqual(result["minimal_observed_covers"], [])
        self.assertEqual(result["uncovered_nodes"], ["c"])

    def test_multiple_minimal_covers_and_supersets(self):
        self.assertEqual(minimal_covers({"a", "b"}, {"single": {"a", "b"}, "one": {"a"}, "two": {"b"}}),
                         [["single"], ["one", "two"]])
        self.assertEqual(minimal_covers(set(), {"one": {"a"}}), [])

    def test_template_only_not_effective_cover(self):
        result = placement_summary({"a", "b"}, {"anti": {"a", "b"}, "selector": {"a"}}, ("anti",))
        self.assertEqual(result["minimal_observed_covers"], [])
        self.assertEqual(result["template_only_blockers"], {"anti": ["a", "b"]})

    def test_topology_witness_not_pod_count(self):
        labels = {"a": {"zone": "east"}, "b": {"zone": "east"}, "c": {"zone": "west"}}
        pods = [{"node": "a", "labels": {"app": "peer"}, "ref": 5}]
        terms = [{"topologyKey": "zone", "labelSelector": {"matchLabels": {"app": "peer"}}}]
        self.assertEqual(anti_affinity_witnesses(terms, labels, pods, "demo"), {"a": {5}, "b": {5}})
        self.assertEqual(anti_affinity_witnesses(terms, labels, [], "demo"), {})
        with self.assertRaises(ValueError):
            anti_affinity_witnesses([terms[0] | {"namespaceSelector": {}}], labels, pods, "demo")
        with self.assertRaises(ValueError):
            anti_affinity_witnesses(terms, labels | {"d": {}}, pods, "demo")

    def test_selectors_validate_all_expressions(self):
        self.assertTrue(selector_matches({}, {"matchExpressions": [{"key": "app", "operator": "NotIn", "values": ["peer"]}]}))
        with self.assertRaises(ValueError):
            selector_matches({}, {"matchLabels": {"app": "peer"}, "matchExpressions": [{"key": "app", "operator": "bad"}]})
        self.assertEqual(anti_affinity_witnesses([{"topologyKey": "zone"}], {"a": {"zone": "east"}},
                                                [{"node": "a", "labels": {}, "ref": 5}], "demo"), {})


if __name__ == "__main__":
    unittest.main()
