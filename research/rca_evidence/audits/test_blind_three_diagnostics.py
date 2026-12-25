import unittest
from types import SimpleNamespace
from blind_three_diagnostics import inspect_joint


class JointDiagnostics(unittest.TestCase):
    def test_decompose_without_repair(self):
        group = ("a", "b")
        audit = SimpleNamespace(ids=("s", "t"), groups={group},
                                options={group: {frozenset(("s", "t"))}})
        def inspect(members, sources):
            return inspect_joint(audit, dict(members=list(members), sources=list(sources)), set("abc"))
        self.assertEqual(inspect("ac","st")["candidate_fix_alone_sufficient"], 1)
        self.assertEqual(inspect("ab","s")["source_fix_alone_sufficient"], 1)
        self.assertEqual(inspect("ac","t")["both_fields_mismatch"], 1)
        self.assertEqual(inspect("ab","z")["unknown_source_id"], 1)
        self.assertEqual(inspect("ab","st")["missing_min_0"], 1)
