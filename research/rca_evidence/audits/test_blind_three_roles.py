import unittest
from copy import deepcopy

from blind_three_roles import assess, prepare
from branch_ledger import Denied
from test_blind_three_arm import row


def scores(case, p):
    return dict(CA=1, FA=int(p["root_cause"] == "b"), JRA=int(p["root_cause"] == "b"))


class RoleTests(unittest.TestCase):
    def test_ambiguity_and_permutation(self):
        r = row()
        flags, profile = assess(r, prepare(r), scores)
        self.assertEqual(flags["lead_same_membership"], 1)
        self.assertEqual(flags["lead_shares_group"], 1)
        self.assertEqual(profile["a"], "mechanism_only_wrong")
        other = deepcopy(r)
        other["body"]["candidates"].reverse()
        for p in other["body"]["candidates"]:
            p["id"] = "new" + p["id"]
        other["lead"] = other["body"]["candidates"][-1]
        other["audit"].groups = {("newb", "newa")}
        self.assertEqual(assess(other, prepare(other), scores)[0], flags)

    def test_overlapping_unequal(self):
        r = row()
        r["body"]["candidates"].append(dict(id="c", root_cause="c", fault_object="x"))
        r["audit"].groups.add(("b", "c"))
        flags, _ = assess(r, prepare(r), scores)
        self.assertEqual(flags["lead_same_membership"], 0)
        self.assertEqual(flags["lead_shares_group"], 1)
        self.assertEqual(flags["any_rival_same_membership"], 0)
        r["audit"].groups = {("a", "c")}
        self.assertEqual(assess(r, prepare(r), scores)[0]["in_group"], 0)

    def test_unbound_candidate(self):
        r = row()
        r["audit"].groups = {("a", "z")}
        with self.assertRaises(Denied):
            prepare(r)

    def test_missing_truth(self):
        r = row()
        with self.assertRaises(Denied):
            assess(r, prepare(r), lambda c, p: dict(CA=1, FA=0, JRA=0))
