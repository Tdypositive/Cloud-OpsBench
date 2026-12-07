"""Tests for the shared, observation-bound action admission policy."""
from types import SimpleNamespace
import unittest

from pydantic import BaseModel

from cdea_actions import select_check, validated_arguments


class Describe(BaseModel):
    namespace: str
    resource_type: str
    name: str


class ActionGateTests(unittest.TestCase):
    def setUp(self):
        self.registry = {
            "DescribeResource": SimpleNamespace(args_schema=Describe),
            "ReadInventory": SimpleNamespace(args_schema=None),
        }
        self.ledger = SimpleNamespace(
            namespace="demo",
            entries=[{"step": 1, "status": "observed", "tool": "ReadInventory", "args": {}}],
            steps=[SimpleNamespace(action_input={}, observation="pod-a pod-b pod-abc")],
        )

    def check(self, name="pod-a", **overrides):
        return {"tool": "DescribeResource", "arguments": {"namespace": "demo",
                "resource_type": "pod", "name": name}, "basis": 1,
                "supports": "The observed object has the failure",
                "challenges": "The observed object has no failure", **overrides}

    def test_strict_arguments(self):
        args = self.check()["arguments"]
        self.assertEqual(validated_arguments("DescribeResource", args, self.registry, "demo"),
                         args | {"resource_type": "pods"})
        for invalid in (args | {"namespace": "other"}, args | {"name": 42}, args | {"extra": True}):
            self.assertIsNone(validated_arguments("DescribeResource", invalid, self.registry, "demo"))
        self.assertIsNone(validated_arguments("Unknown", {}, self.registry, "demo"))
        self.assertEqual(validated_arguments("ReadInventory", {}, self.registry, "demo"), {})
        self.assertIsNone(validated_arguments("ReadInventory", {"extra": True}, self.registry, "demo"))

    def test_anchor_and_discriminating_outcomes(self):
        valid = self.check()
        best, allowed = select_check([self.check("pod"), self.check("missing"),
                                      self.check(basis=True), self.check(basis=99),
                                      self.check(challenges=valid["supports"].upper()),
                                      valid], self.ledger, self.registry)
        self.assertEqual(best, valid)
        self.assertEqual(allowed, [valid])

    def test_duplicate_alias_and_previously_attempted(self):
        original = self.check()
        alias = self.check(arguments=original["arguments"] | {"resource_type": "pods"})
        self.assertEqual(select_check([original, alias], self.ledger, self.registry),
                         (original, [original]))
        self.ledger.entries.append({"step": 2, "status": "error", "tool": "DescribeResource",
                                    "args": alias["arguments"]})
        self.ledger.steps.append(SimpleNamespace(action_input=alias["arguments"], observation="error"))
        self.assertEqual(select_check([original], self.ledger, self.registry), (None, []))

    def test_deterministic_compatibility_ranking(self):
        a, b = self.check("pod-a"), self.check("pod-b")
        self.assertEqual(select_check([b, a], self.ledger, self.registry), (a, [b, a]))

    def test_error_observation_is_not_an_anchor(self):
        self.ledger.entries[0]["status"] = "error"
        self.assertEqual(select_check([self.check()], self.ledger, self.registry), (None, []))


if __name__ == "__main__":
    unittest.main()
