import unittest
from asrs_decision import Candidate, Finding
from cdea_binding_followup import binding_followups


def event(ref, axis, refs, after="supported", key="h"):
    row = dict(candidate=key, condition=axis, refs=refs, after=after)
    return dict(ref=ref, effect=dict(attributed=[row]))


class TestBindingFollowups(unittest.TestCase):
    def setUp(self):
        self.first = event(-1, "B", [1, -1])
        self.second = event(-2, "M", [1, -1, -2])
        self.binding = Finding(frozenset([1, -1]))
        self.test = Finding(frozenset([1, -1, -2]))
        self.observed = dict.fromkeys([1, -1, -2])

    def audit(self, actions=None, scope="snapshot"):
        c = Candidate("h", scope, self.binding, self.test, self.test, Finding())
        return binding_followups(actions or [self.first,self.second], self.observed, [(c,{})])

    def test_decreasing_ids(self):
        self.assertEqual(self.audit()[-1][0]["later_ref"], -2)

    def test_later_native(self):
        self.test = Finding(frozenset([1,-1]))
        self.assertEqual(self.audit([self.first,event(1,"L",[1,-1])])[-1][0]["condition"], "L")

    def test_reverse(self):
        self.assertFalse(self.audit([self.second,self.first]))

    def test_same_receipt(self):
        self.first["effect"]["attributed"] += event(-1,"M",[1,-1])["effect"]["attributed"]
        self.assertFalse(self.audit([self.first]))

    def test_other_candidate(self):
        self.assertFalse(self.audit([self.first,event(-2,"L",[-1,-2],key="other")]))

    def test_missing_receipt(self):
        del self.observed[1]
        self.assertFalse(self.audit())

    def test_stale_binding(self):
        self.binding = Finding(frozenset([1]))
        self.assertFalse(self.audit())

    def test_conflict(self):
        self.test = Finding(source_conflicts=frozenset([-1,-2]))
        self.assertFalse(self.audit())

    def test_no_overlap(self):
        self.assertFalse(self.audit([self.first,event(-2,"L",[1,-2])]))

    def test_exclude_semantic(self):
        self.assertFalse(self.audit(scope="proposal"))

    def test_refutation(self):
        self.test = Finding(negative=frozenset([-1,-2]))
        out=self.audit([self.first,event(-2,"M",[-1,-2],"refuted")])
        self.assertEqual(out[-1][0]["verdict"],"refuted")

    def test_no_exclusion(self):
        self.assertFalse(self.audit([self.first,event(-2,"X",[-1,-2])]))

    def test_equivalent_repeat_replaces_later_ref(self):
        e = dict(tool="Read", args={"obj":"a"}, observation_sha256="123")
        self.observed.update({-2:e, 4:dict(e)})
        self.test = Finding(frozenset([-1,4]))
        self.assertEqual(self.audit()[-1][0]["later_ref"], -2)

    def test_different_receipt_cannot_replace_later_ref(self):
        e = dict(tool="Read", args={"obj":"a"}, observation_sha256="123")
        self.test = Finding(frozenset([-1,4]))
        for diff in [dict(tool="Other"),dict(args={"obj":"b"}),dict(observation_sha256="xyz")]:
            self.observed.update({-2:e, 4:dict(e,**diff)})
            self.assertFalse(self.audit())
