from unittest import TestCase
from causal112 import geometry, event_signals, active_owner, sourced_followups


class Contribution(TestCase):
    def test_partial_union(self):
        x=geometry([1,2,3],{"a":[1],"b":[2,3]},"a",[2,3],True)
        self.assertTrue(x["joint_only"] and x["multiple"] and x["scope_only"])
        self.assertFalse(x["alone"] or x["residual"])
        self.assertEqual(x["relax"],{"a":1,"b":2})

    def test_overlap_cannot_clear_twice(self):
        x=geometry([1,2,3],{"a":[1,2],"b":[2,3]},"b",[2,3],True)
        self.assertEqual(x["overlap"],1)
        self.assertTrue(x["residual"])
        self.assertEqual(x["own_relax"],1)

    def test_full_single_mechanism(self):
        x=geometry([1,2],{"a":[1,2],"b":[2]},"b",[2],False)
        self.assertFalse(x["joint_only"] or x["multiple"] or x["own_relax"])

    def test_uncovered(self):
        x=geometry([1,2,3],{"a":[1],"b":[2]},"b",[2],False)
        self.assertFalse(x["joint_only"] or x["multiple"])
        self.assertEqual(x["uncovered"],1)

    def test_bad_domain(self):
        for nodes,blocked in (([],[]),([1,1],[1]),([1],[2]),([1],[1,1])):
            self.assertIsNone(geometry(nodes,{"a":blocked},"a",[],True))

    def test_rename(self):
        a=geometry([1,2],{"a":[1],"b":[2]},"a",[2],True)
        b=geometry([8,4],{"z":[4],"w":[8]},"w",[4],True)
        for k in ("multiple","own_relax","scope_only","joint_only"):
            self.assertEqual(a[k],b[k])

    def test_event_scope(self):
        raw="1m FailedScheduling pod/item-1 message\n2026-01-01T11:11:00Z Updated pod/item-2"
        self.assertFalse(event_signals(raw,"item")["pod_line"])
        self.assertTrue(event_signals(raw,"item-1")["scheduling"])
        self.assertFalse(event_signals(raw,"item-1")["time_hint"])
        self.assertTrue(event_signals(raw,"item-2")["change_hint"])

    def test_active_revision(self):
        raw="Name: a\nNamespace: n\nNewReplicaSet: rs (1/1)"
        self.assertTrue(active_owner(raw,"n","a","rs"))
        for r in (raw+"\nName: a",raw.replace("rs","rs-b"),raw.replace(": n",": x")):
            self.assertFalse(active_owner(r,"n","a","rs"))

    def test_followup_needs_same_key_and_novel_source(self):
        old=[("other","reuse",1)]
        new=[("other","wrong",2),("goal","reuse",2),("goal","stale",1),("goal","fresh",2)]
        self.assertEqual(sourced_followups(old,new,"goal",2),["fresh"])

    def test_unique_displayed_filter(self):
        from causal112 import isolated_node
        blocked={"a":[1,2],"b":[2,3]}
        self.assertTrue(isolated_node(blocked,"a",1))
        self.assertFalse(isolated_node(blocked,"a",2))
        self.assertFalse(isolated_node(blocked,"a",3))
        self.assertFalse(isolated_node(blocked,"a",4))
