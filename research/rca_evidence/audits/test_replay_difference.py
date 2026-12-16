import io
import json
import unittest
from contextlib import redirect_stdout
from replay_difference import require_equal


class DifferenceTests(unittest.TestCase):
    def failure(self, old, new, section="advice.json"):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(AssertionError):
            require_equal(section, old, new)
        self.assertNotIn("PRIVATE", out.getvalue())
        return json.loads(out.getvalue().split(" ", 1)[1])

    def test_equal_silent(self):
        out = io.StringIO()
        with redirect_stdout(out):
            require_equal("advice.json", [{"status": "ok"}], [{"status": "ok"}])
        self.assertEqual(out.getvalue(), "")

    def test_new_metadata_still_fails(self):
        r = self.failure([{"selected_basis": {}}], [{"selected_basis": {"scoped_capabilities": []}}])
        self.assertEqual(r["path"], [0, "selected_basis", "scoped_capabilities"])
        self.assertEqual(r["change"], "added")

    def test_changed_receipt_before_extra_metadata(self):
        r = self.failure({"read": {"receipt": 1}}, {"read": {"receipt": 2}, "observation_contract": {}})
        self.assertEqual(r["path"], ["read", "receipt"])

    def test_unknown_fields_and_values_private(self):
        r = self.failure([{"PRIVATE": "PRIVATE1"}], [{"PRIVATE": "PRIVATE2"}], "observations.json")
        self.assertEqual(r["path"], [0, "*"])

    def test_missing_key(self):
        self.assertEqual(self.failure({"PRIVATE": 1}, {})["change"], "removed")

    def test_list_size(self):
        self.assertEqual(self.failure([1], [1,2])["path"], [1])

    def test_type(self):
        self.assertEqual(self.failure(1, "PRIVATE")["change"], "type")

    def test_limit(self):
        a,b = 1,2
        for _ in range(20):
            a,b = [a],[b]
        self.assertEqual(self.failure(a,b,"online_evidence")["change"], "depth_limit")

    def test_private_section_rejected(self):
        with self.assertRaises(ValueError):
            require_equal("PRIVATE", 1, 2)
