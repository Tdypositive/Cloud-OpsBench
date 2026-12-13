import unittest

from cdea_stagnation import capability_boundary, synthesis_handoff


class StalledCapabilityTest(unittest.TestCase):
    def test_direct_discriminator_and_context_are_not_interchangeable(self):
        q = {"goal": "scoped_comparison", "window": "incident",
             "target": "app/probe", "basis_refs": [1],
             "observability": {
                 "direct_discriminators": {"direct_trace": "no_validated_acquisition_path",
                                           "other_signal": "available"},
                 "context_channels": {"GetRecentLogs": "application_logs",
                                      "ListCodeFiles": "source_inventory"},
                 "unmodeled_registered_tools": ["new_registered_tool"],
             }}
        delivered = set()
        def handoff(observed):
            return synthesis_handoff([q], {"scoped_comparison"}, observed, (), delivered)
        self.assertIsNone(handoff({2}))
        packet = handoff({1, 2})
        row, = packet["comparisons"]
        cap = row["capability_boundary"]
        self.assertEqual(cap["unavailable_in_validated_planner"], ["direct_trace"])
        self.assertEqual(cap["context_only_for_these_discriminators"]["GetRecentLogs"], "application_logs")
        self.assertEqual(cap["unmodeled_registered_tools"], ["new_registered_tool"])
        self.assertNotIn("other_signal", cap["unavailable_in_validated_planner"])
        self.assertTrue(cap["absence_in_native_tools_not_inferred"])
        self.assertIsNone(handoff({1, 2, 3}))

    def test_each_scope_axis_is_independent_and_legacy_ambiguity_fails_closed(self):
        from native_progress import question_key
        q = dict(goal="read", window="w", entry="front", target="app/core",
                 dimension="cpu", basis_refs=[1])
        for field in ("window", "entry", "target", "dimension"):
            new = dict(q, **{field:"another"})
            self.assertIsNone(synthesis_handoff([q,new], {"read"}, {1}, (), set()))
            result = synthesis_handoff([q,new], {question_key(q)}, {1}, (), set())
            row, = result["comparisons"]
            self.assertEqual(row["scope"][field], q[field])

    def test_unrelated_untyped_scope_does_not_get_fabricated_tool_restrictions(self):
        self.assertIsNone(capability_boundary({}))
        self.assertIsNone(capability_boundary({"context_channels": {"GetRecentLogs": "application_logs"}}))
