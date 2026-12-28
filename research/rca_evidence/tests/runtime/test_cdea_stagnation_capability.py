import json
from types import SimpleNamespace as NS
import unittest

from cdea_stagnation import HandoffLifecycle, capability_boundary, synthesis_handoff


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


class HandoffLifecycleTest(unittest.TestCase):
    def setUp(self):
        self.life=HandoffLifecycle()
        self.alpha=dict(goal="compare", window="a", entry="front", target="app/a",
                        dimension="measurement", basis_refs=[1], observability={
                            "direct_discriminators":{"predicate":"no_validated_acquisition_path"}})
        self.beta=dict(self.alpha,window="b",basis_refs=[2])

    def prepare(self, step, rows, empty=True):
        from native_progress import question_key
        return self.life.prepare(step,rows,{question_key(q) for q in rows},{1,2},(),
                                 empty_frontier=empty)

    def exchange(self, step, action_kind, rows, empty=True):
        views=self.prepare(step,rows,empty)
        prompt="native prompt"+json.dumps(views)
        self.life.bind_prompt(step,prompt)
        self.life.observe(NS(step_id=step,prompt=prompt,action_type=action_kind))
        return views

    def test_projection_not_delivery_and_forged_response_mismatch(self):
        packet,_=self.prepare(8,[self.alpha])
        self.assertFalse(self.life.records)
        prompt=json.dumps(packet)
        self.life.bind_prompt(8,prompt)
        self.life.observe(NS(step_id=7,prompt=prompt+"foreign",action_type="invalid"))
        self.assertEqual(self.life.events[-1]["state"],"native_outcome_unverified")
        self.assertEqual(self.exchange(9,"tool",[self.alpha]),(None,None))
        self.assertEqual(set(self.life.events[-1]),{"step","id","state"})

    def test_undelivered_handoff_cannot_schedule_recovery(self):
        self.prepare(8,[self.alpha])
        self.life.bind_prompt(8,"native prompt does not contain packet ID")
        self.life.observe(NS(step_id=8,prompt="native prompt",action_type="invalid"))
        self.assertEqual(self.exchange(9,"tool",[self.alpha]),(None,None))
        self.assertEqual(self.life.events[-1]["state"],"delivery_unverified")

    def test_scope_recovery_does_not_replay_full_handoff_or_reset_sibling(self):
        first,_=self.exchange(8,"invalid",[self.alpha])
        packet,repair=self.exchange(9,"tool",[self.alpha,self.beta])
        row,=packet["comparisons"]
        gap,=repair["unresolved"]
        self.assertEqual(row["scope"]["window"],"b")
        self.assertEqual(gap["scope"]["window"],"a")
        self.assertEqual(gap["ids"],first["comparisons"][0]["ids"])
        self.assertNotIn("capability_boundary",gap)
        self.assertEqual(self.exchange(10,"submit",[self.alpha,self.beta]),(None,None))

    def test_expired_scope_does_not_reoffer_old_format_recovery(self):
        self.exchange(8,"invalid",[self.alpha])
        self.assertEqual(self.exchange(9,"tool",[]),(None,None))
        self.assertEqual(self.exchange(10,"tool",[self.alpha]),(None,None))
        self.assertEqual(self.life.events[-1]["state"],"format_recovery_not_current")

    def test_changed_context_does_not_rearm_unobservable_predicate(self):
        self.exchange(8,"tool",[self.alpha])
        other=dict(self.alpha,placement_status="new context", source_input_status="more files")
        self.assertEqual(self.exchange(9,"tool",[other]),(None,None))

    def test_native_transport_error_is_not_an_invalid_model_response(self):
        packet,_=self.prepare(8,[self.alpha])
        prompt=json.dumps(packet)
        self.life.bind_prompt(8,prompt)
        self.life.observe(NS(step_id=8,prompt=prompt,action_type="invalid",
                             error="ModelRunner error: provider unavailable"))
        self.assertEqual(self.life.events[-1]["state"],"native_execution_failure_not_protocol")
        self.assertEqual(self.exchange(9,"tool",[self.alpha]),(None,None))

    def test_new_capability_is_not_a_new_proof(self):
        self.exchange(8,"tool",[self.alpha])
        changed=dict(self.alpha, observability={"direct_discriminators":{"predicate":"available"}})
        self.assertEqual(self.exchange(9,"tool",[changed],empty=False),(None,None))
        self.assertEqual(self.life.events[-1]["state"],"native_response_gap_not_resolved_by_protocol")
