import json
from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from experiment_archive import create_archive, verify_archive


class ExperimentArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "runs"
        self.root.mkdir()
        self.private = self.base / "private"
        self.private.mkdir(mode=0o700)
        self.destination = self.private / "run.zip"
        self.arm = self.root / "boutique/service/1/direct_autonomous"
        self.arm.mkdir(parents=True)
        self.write(self.root / "plan.json", {"assignments": [{"case": "boutique/service/1", "arms": ["direct_autonomous"]}]})
        self.write(self.root / "provider_binding.json", {"schema": 1})
        self.write(self.root / "execution_events.jsonl", {"event": "completed"})
        for name in ("trace.json", "ledger.json", "reviews.json", "observations.json", "execution.json"):
            self.write(self.arm / name, {})
        self.write(self.arm / "result.json", {"status": "accept", "model_calls": 1})
        self.write(self.arm / "model.jsonl", {"round": 1, "prompt": "synthetic prompt", "prompt_sha256": sha256(b"synthetic prompt").hexdigest(), "text": "synthetic output"})

    def write(self, path, value):
        path.write_text(json.dumps(value) + "\n", encoding="utf-8")

    def test_complete_and_hash_verified(self):
        manifest = create_archive(self.root, self.destination)
        self.assertTrue(manifest["coverage"]["all_complete"])
        self.assertEqual(verify_archive(self.destination), manifest)
        self.assertEqual(len(manifest["files"]), 10)
        if os.name == "posix":
            self.assertEqual(self.destination.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            create_archive(self.root, self.destination)

    def test_missing_prompt_is_explicitly_partial(self):
        self.write(self.arm / "model.jsonl", {"round": 1, "text": "response"})
        with self.assertRaises(ValueError):
            create_archive(self.root, self.destination)
        self.assertFalse(self.destination.exists())
        manifest = create_archive(self.root, self.destination, allow_partial=True)
        self.assertFalse(manifest["coverage"]["all_complete"])
        self.assertEqual(manifest["coverage"]["complete"], 0)

    def test_missing_observations_and_request_count(self):
        (self.arm / "observations.json").unlink()
        manifest = create_archive(self.root, self.destination, allow_partial=True)
        self.assertIn("observations.json", manifest["coverage"]["assignments"][0]["missing"])
        self.destination.unlink()
        self.write(self.arm / "observations.json", {})
        self.write(self.arm / "result.json", {"model_calls": 2})
        with self.assertRaises(ValueError):
            create_archive(self.root, self.destination)

    def test_known_secret_refuses_and_removes_partial_zip(self):
        with patch.dict(os.environ, {"RCA_API_KEY": "example-test-only-value"}):
            self.write(self.arm / "trace.json", {"observation": "example-test-only-value"})
            with self.assertRaises(ValueError):
                create_archive(self.root, self.destination)
        self.assertFalse(self.destination.exists())

    def test_repository_destination_and_symlink_refused(self):
        (self.base / ".git").mkdir()
        with self.assertRaises(ValueError):
            create_archive(self.root, self.destination)
        (self.base / ".git").rmdir()
        if hasattr(os, "symlink") and os.name == "posix":
            (self.root / "link.json").symlink_to(self.arm / "trace.json")
            with self.assertRaises(ValueError):
                create_archive(self.root, self.destination)

    def test_prompt_hash_mismatch_refused(self):
        self.write(self.arm / "model.jsonl", {"round": 1, "prompt": "altered", "prompt_sha256": "wrong"})
        with self.assertRaises(ValueError):
            create_archive(self.root, self.destination)
