import unittest

from blind_event_scope import binding


class Binding(unittest.TestCase):
    def test_scope_requires_independent_focus_and_valid_order(self):
        for state in ("toward_enabled", "toward_disabled"):
            answer = dict(event=dict(node="b", state=state))
            checked = dict(event="ordered")
            self.assertEqual(binding("a", state, answer, checked), "other_node")
            self.assertEqual(binding("b", state, answer, checked), "same_node")
            for focus, result in [(None, checked), ("b", None), ("b", dict(event="unsupported")),
                                  ("b", dict(event="single"))]:
                self.assertEqual(binding(focus, state, answer, result), "unknown")
            for ambiguous in ("state_conflict", "order_unknown", "single", "empty"):
                self.assertEqual(binding("b", ambiguous, answer, checked), "unknown")
