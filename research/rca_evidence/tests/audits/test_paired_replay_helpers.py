"""Offline contracts shared by the pinned comparison scripts."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import asrs_paired_replay
import cdea_native_pairs
import cdea_offer_pairs
import cdea_ranking_ablation
import paired_replay_helpers as helpers


class PairedReplayTests(unittest.TestCase):
    def test_original_imports(self):
        for module in (cdea_native_pairs, cdea_offer_pairs):
            self.assertIs(module.summarize_plan, helpers.summarize_plan)
            self.assertIs(module.cases_at, helpers.cases_at)
            self.assertIs(module.append, helpers.append)
        self.assertIs(cdea_ranking_ablation.digest, helpers.digest)
        self.assertIs(asrs_paired_replay.digest, helpers.digest)

    def test_frozen_manifests(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "research/rca_evidence/runtime"
            runtime.mkdir(parents=True)
            for file, cases, field, extra in (
                ("development_cohort", ["b", "a"], "detailed_reads_this_development_sequence", "d"),
                ("graded_pilot_cohort", ["b", "c"], "additional_detailed_reads_stage28", "e"),
            ):
                (runtime / (file + ".json")).write_text(json.dumps({
                    "cases": cases, "provenance": {field: [extra]},
                }))
            self.assertEqual(helpers.cases_at(root), list("abcde"))

    def test_receipt_and_failed_read(self):
        entries = []
        ledger = SimpleNamespace(entries=entries, append=entries.append)
        tool = Mock()
        tool._run.side_effect = [42, ValueError("detail"), RuntimeError()]
        for i in range(2):
            helpers.append(ledger, {"read": tool}, "read", {"index": i})
        self.assertEqual([(e.step_id, e.observation, e.error) for e in entries],
                         [(1, "42", None), (2, "", "ValueError")])
        self.assertEqual(entries[1].action_input, {"index": 1})
        with self.assertRaises(RuntimeError):
            helpers.append(ledger, {"read": tool}, "read", {})
        self.assertEqual(len(entries), 2)

    def test_plan_fingerprints_and_optional_priorities(self):
        plan = dict(pool=[{"signature": "乙"}, {"signature": "a"}], selected=None,
                    policy_comparison=dict(cdea="乙", direct_fill="a",
                                           feasible_actions=2, status="ready"))
        summary = helpers.summarize_plan(plan)
        expected = '[{"signature":"a"},{"signature":"乙"}]'
        self.assertEqual(summary["pool"], sha256(expected.encode()).hexdigest())
        self.assertEqual(summary["selected"], helpers.digest(None))
        self.assertNotIn("乙", repr(summary))
        self.assertIsNone(summary["quality"])
        self.assertFalse(summary["joint_changed"])
        plan["pool"].reverse()
        plan["joint_priority"] = dict(status="evaluated", changed_selection=True)
        self.assertEqual(helpers.summarize_plan(plan),
                         dict(summary, joint="evaluated", joint_changed=True))
