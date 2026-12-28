"""The usage census counts traces, not calls, and excludes setup and teardown."""
import ast
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import runtime_inventory as inventory
import runtime_usage as usage


class CloudOpsHarness:
    def run_case(self, action):
        return action() + action()


class InventoryTests(unittest.TestCase):
    def test_historical_pairs_are_inventoried_once(self):
        from inventory97 import cdea_sources, GROUPS
        files = cdea_sources(inventory.RESEARCH)
        paired = {name for name, path in files.items()
                  if path.parent == inventory.RESEARCH / "audits/pairs"}
        self.assertEqual(paired, {"cdea_" + key for key in GROUPS["offline_or_paired"].split()})
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for folder in ("runtime", "audits/pairs"):
                path = root / folder / "cdea_extra.py"
                path.parent.mkdir(parents=True)
                path.touch()
            with self.assertRaisesRegex(ValueError, "Duplicate CDEA module"):
                cdea_sources(root)

    def test_cycle_and_conditional_import(self):
        tree = ast.parse("import b as alias\nif enabled:\n    from c import fn\n")
        graph = {"a": set(inventory.imports(tree)), "b": {"a"}, "c": set(), "other": set()}
        self.assertEqual(inventory.closure(graph, "a"), {"a", "b", "c"})

    def test_boundary_and_deduplication(self):
        def before():
            return 1

        def during():
            return 2

        def fixture():
            before()
            CloudOpsHarness().run_case(during)
            before()

        code = CloudOpsHarness.run_case.__code__
        with patch.object(usage, "HARNESS", code.co_filename), patch.object(
                usage, "FILES", {code.co_filename: "fixture"}):
            _, (span,) = usage.measure(fixture, native=True)
        profile = usage.Coverage()
        profile.record(span)
        self.assertEqual(profile.modules, {"fixture": 1})
        self.assertEqual(profile.functions, {"fixture:CloudOpsHarness.run_case": 1,
                                             "fixture:" + during.__qualname__: 1})

    def test_restore_profiler_after_failure(self):
        previous = sys.getprofile()
        with self.assertRaises(ZeroDivisionError):
            usage.measure(lambda: 1 / 0, native=False)
        self.assertIs(sys.getprofile(), previous)

    def test_reject_impossible_counts(self):
        data = dict(runs=2, modules={"a": 1}, functions={"a:f": 2})
        with self.assertRaisesRegex(ValueError, "Invalid coverage"):
            inventory.counts({"a": Path("a.py")}, dict.fromkeys(inventory.SCOPES, data))
