"""Compatibility for python -m unittest discover -s research/rca_evidence/runtime."""
import os
import sys
import unittest

from rca_layout import RESEARCH, pythonpath


def load_tests(loader, tests, pattern):
    # Child interpreters in the native integration tests need the same imports.
    paths = pythonpath(tests=True).split(os.pathsep)
    sys.path[:0] = [p for p in paths if p not in sys.path]
    prior = os.environ.get("PYTHONPATH", "").split(os.pathsep)
    os.environ["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(paths + [p for p in prior if p]))
    return unittest.TestLoader().discover(str(RESEARCH / "tests/runtime"), pattern or "test*.py")
