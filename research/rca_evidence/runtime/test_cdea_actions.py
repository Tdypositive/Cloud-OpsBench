"""Tests for the shared, observation-bound action admission policy."""
from types import SimpleNamespace
import unittest

from pydantic import BaseModel

from cdea_actions import Check, select_check, validated_arguments
from cdea import remaining_tools
from cdea_advisor import CDEAAdvisor
from observation_helpers import inventory, scoped_warnings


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



class CandidateContractTests(unittest.TestCase):
    def test_inventory_rejects_invalid_rows(self):
        raw = ("NAME READY STATUS RESTARTS AGE\npod-a 0/1 Pending 0 2m\n"
               "pod-b 1/1 Running 2 3m\nBad_Name 0/1 Pending 0 2m\n"
               "pod-c ?/1 Pending 0 2m\npod-d 0/1 Pending x 2m")
        self.assertEqual(inventory(raw), {
            "pod-a": {"ready": 0, "expected": 1, "status": "Pending", "restarts": 0},
            "pod-b": {"ready": 1, "expected": 1, "status": "Running", "restarts": 2},
        })

    def test_warnings_require_identity_and_owner(self):
        raw = ("Name: pod-a\nNamespace: demo\nControlled By: ReplicaSet/app-a\n"
               "Warning FailedScheduling no eligible nodes\n"
               "Warning FailedScheduling no eligible nodes")
        self.assertEqual(len(scoped_warnings(raw, "demo", "pod-a", "app-a", 1)), 1)
        self.assertEqual(scoped_warnings(raw, "other", "pod-a", "app-a", 1), [])
        self.assertEqual(scoped_warnings(raw, "demo", "pod-a", "app-b", 1), [])

    def test_remaining_budget_is_executor_owned(self):
        self.assertEqual(remaining_tools(SimpleNamespace(calls=1, remaining=0)), 0)
        self.assertEqual(remaining_tools(SimpleNamespace(calls=20, remaining=5)), 5)
        self.assertEqual(remaining_tools(SimpleNamespace(calls=30, remaining=-1)), 0)
        self.assertEqual(remaining_tools(SimpleNamespace(calls=3)), 17)

    def test_advisor_respects_nondefault_budget(self):
        tools = SimpleNamespace(calls=0, remaining=0)
        advisor = CDEAAdvisor(SimpleNamespace(build=lambda _: "base"), {}, tools)
        check = Check("pod", "DescribeResource", {"name": "pod-a"})
        advisor.choices = lambda _: ("question", [check], [1])
        state = SimpleNamespace(metadata={"namespace": "demo"}, history=[], current_step=0)
        self.assertEqual(advisor.build(state), "base")
        self.assertIsNone(advisor.records[-1]["recommended"])
        tools.calls, tools.remaining = 20, 2
        self.assertIn("DescribeResource", advisor.build(state))
        self.assertEqual(advisor.records[-1]["recommended"], {"tool": check.tool, "arguments": check.arguments})

    def test_advisor_import_without_pilot_modules(self):
        import subprocess
        import sys
        from pathlib import Path
        subprocess.run([sys.executable, "-c",
                        "import sys; import cdea_advisor; "
                        "assert not {'cdea_control','controller','run_v210'}.intersection(sys.modules)"],
                       cwd=Path(__file__).resolve().parent, check=True, capture_output=True, text=True)


if __name__ == "__main__":
    unittest.main()
