import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from audit_runtime_imports import collect, digest


class AuditImportsTests(unittest.TestCase):
    def test_archived_origin_and_collision(self):
        with tempfile.TemporaryDirectory(prefix="rca-v31-runtime-") as directory:
            base = Path(directory)
            runtime = base / "repo" / "research" / "runtime"
            archive = base / "study" / "old"
            runtime.mkdir(parents=True)
            archive.mkdir(parents=True)
            current = runtime / "selection.py"
            historical = archive / "selection.py"
            current.write_text("new", encoding="utf-8")
            historical.write_text("old", encoding="utf-8")
            mods = {"selection": SimpleNamespace(__file__=str(historical)),
                    "unrelated": SimpleNamespace(__file__=str(base / "missing.py"))}
            rows = collect(mods, base / "repo", {"study/old/selection.py": digest(historical)},
                           [str(runtime), str(archive)], runtime_dir=runtime, study="study")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["source"], "archive")
            self.assertTrue(rows[0]["matches_archived_bytes"])
            self.assertEqual(rows[0]["other_visible_candidates"],
                             [{"source": "runtime", "path": "selection.py"}])

    def test_runtime_alias(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            source = base / "cdea.py"
            source.write_text("pass", encoding="utf-8")
            mod = SimpleNamespace(__file__=str(source))
            rows = collect({"selection": mod, "cdea": mod}, base.parent, {}, [],
                           runtime_dir=base)
            self.assertEqual([row["module"] for row in rows], ["cdea", "selection"])
            self.assertTrue(all(row["path"] == "cdea.py" for row in rows))


if __name__ == "__main__":
    unittest.main()
