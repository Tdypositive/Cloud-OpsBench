"""Paths for the original flat Python module names used by the archived Agent.

Only the folders listed below participate in imports. Never search downloaded
data, historical approvals or arbitrary directories under the repository.
"""
from pathlib import Path
import os
import sys

RUNTIME = Path(__file__).resolve().parent
RESEARCH = RUNTIME.parent
RUNTIME_DIRS = (RUNTIME,) + tuple(RUNTIME / name for name in (
    "acquisition", "stopping", "state", "integration", "evidence", "review",
    "experiments", "offline",
))
AUDIT_DIRS = tuple(RESEARCH / "audits" / name for name in (
    ".", "analysis", "diagnosis", "stages_100_114", "stages_071_099", "blind", "rounds", "pairs",
))
PREFLIGHT_DIRS = (RESEARCH / "preflight/stages", RESEARCH / "preflight/historical")
TEST_DIRS = tuple(RESEARCH / "tests" / name for name in ("runtime", "audits", "preflight")) + (RESEARCH / "tests",)


def module_files(root=RUNTIME):
    """Index source files for static audits, including nested algorithm code."""
    files = {}
    for path in sorted(Path(root).rglob("*.py")):
        if path.stem in files:
            raise ValueError(f"Ambiguous module: {path} and {files[path.stem]}")
        files[path.stem] = path
    return files


def activate():
    """Support invoking the public entry scripts directly from any working directory."""
    sys.path[:0] = [str(p) for p in RUNTIME_DIRS if str(p) not in sys.path]


def pythonpath(*, tests=False):
    dirs = RUNTIME_DIRS + AUDIT_DIRS + (RESEARCH / "accounting",) + PREFLIGHT_DIRS
    if tests:
        dirs += TEST_DIRS
    return os.pathsep.join(str(p) for p in dirs)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Print the paths for offline RCA research.")
    parser.add_argument("--tests", action="store_true", help="include shared test fixtures")
    print(pythonpath(tests=parser.parse_args().tests))
