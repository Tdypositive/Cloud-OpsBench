"""Offline tests only. Do not import launchers that execute on module load."""
import ast
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import branch_budget as policy


REPO = "Tdypositive/Cloud-OpsBench"
REF = "refs/heads/research/rca-selective-intervention-2026-12-17"


class BranchBudget(unittest.TestCase):
    def test_scope(self):
        ledger = {"limit": 30_000_000}
        for repo, ref in [(REPO, REF), (REPO, REF+"-copy"), ("fork/Cloud-OpsBench", REF),
                          (REPO, "refs/tags/"+REF[11:]), ("", "")]:
            with self.subTest(repo=repo, ref=ref), patch.dict(os.environ, GITHUB_REPOSITORY=repo, GITHUB_REF=ref):
                expected = None if (repo, ref) == (REPO, REF) else 30_000_000
                self.assertEqual(policy.cumulative_limit(ledger), expected)
                self.assertEqual(ledger, {"limit": 30_000_000})

    def test_exact_boundaries(self):
        args = dict(spent=6, reserve=4, batch_limit=10, prior=90)
        self.assertTrue(policy.can_reserve(**args, cumulative=100))
        self.assertFalse(policy.can_reserve(**args, cumulative=99))
        args["prior"] = 10**15
        self.assertTrue(policy.can_reserve(**args, cumulative=None))
        args["spent"] += 1
        self.assertFalse(policy.can_reserve(**args, cumulative=None))
        with self.assertRaises(ValueError):
            policy.can_reserve(**dict(args, reserve=-1), cumulative=None)
        with self.assertRaises(ValueError):
            policy.cumulative_limit({"limit": False})

    def test_detached_launchers(self):
        # The runner copies only the launcher before switching to a frozen tree.
        directory = Path(__file__).resolve().parents[2] / "preflight/stages"
        for name in ("polling_six", "selective_six", "stall_fork"):
            path = directory / (name + ".py")
            source = ast.parse(path.read_text())
            functions = {f.name: f for f in source.body if isinstance(f, ast.FunctionDef)}
            self.assertTrue(any(isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                                and node.func.id == "check_cumulative" for node in ast.walk(functions["guard"])))
            scope = dict(os=os, total=lambda: 50_000_000, doc={"limit": 30_000_000},
                         budget=SimpleNamespace(REQUEST_RESERVATION=1))
            isolated = ast.Module(body=[functions["check_cumulative"]], type_ignores=[])
            exec(compile(isolated, str(path), "exec"), scope)
            with self.subTest(name=name), patch.dict(os.environ, GITHUB_REPOSITORY=REPO, GITHUB_REF=REF):
                scope["check_cumulative"]()
                os.environ["GITHUB_REF"] += "-copy"
                with self.assertRaises(RuntimeError):
                    scope["check_cumulative"]()
