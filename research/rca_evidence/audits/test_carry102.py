"""Only freshly verified checks can retain their original explanation once."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch
from carry102 import after, render


class Carry(unittest.TestCase):
    def setUp(self):
        packet = dict(check={"tool":"test"})
        self.previous = dict(request=2, reason="offer", packet=packet)
        self.current = dict(request=3, reason="carry", packet=packet)
        self.last = NS(action_type="internal", action_name="SelectSymptom", step_id=2,
                       error=None, action_input={"symptom_id":"id"}, prompt=render(packet)+"why")
        self.note = "why"

    def decide(self):
        with patch("carry102.section", return_value="graph"):
            return after(None, [self.last], self.previous, self.current, "graph", None,
                         lambda *args:self.note)

    def test_valid(self):
        self.assertEqual(self.decide(),"why")

    def test_no_repeat(self):
        self.previous["reason"] = "carry"
        self.assertFalse(self.decide())

    def test_error(self):
        self.last.error = "invalid"
        self.assertFalse(self.decide())

    def test_changed_packet(self):
        self.current["packet"] = dict(check={"tool":"other"})
        self.assertFalse(self.decide())

    def test_unseen_note(self):
        self.note = "new"
        self.assertFalse(self.decide())

    def test_lost_provenance(self):
        self.note = ""
        self.assertFalse(self.decide())

    def test_stale_selection(self):
        self.current["request"] += 1
        self.assertFalse(self.decide())
