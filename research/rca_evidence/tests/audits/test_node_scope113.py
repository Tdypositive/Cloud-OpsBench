from unittest import TestCase
from node_scope113 import isolated, pick, overlay_steps


class Controls(TestCase):
    def test_scope(self):
        k=(("scope",),"condition@candidate")
        b=[(k,{"condition":["a","b"],"other":["b"]})]
        self.assertEqual(isolated(b,"condition","a",[k]),[k])
        self.assertFalse(isolated(b,"condition","b",[k]))
        self.assertFalse(isolated(b,"condition","a",[(("else",),k[1])]))
        self.assertFalse(isolated(b,"condition","a",[k,(("else",),k[1])]))

    def test_rename_and_order(self):
        for n in ("first","last"):
            a,b=dict(key=n,isolated=True),dict(key="other",isolated=False)
            self.assertEqual(pick([b,a]),n)
            self.assertEqual(pick([a,a,b]),n)
            self.assertIsNone(pick([a,dict(b,isolated=True)]))

    def test_veto(self):
        for flag in ("conflict","busy","repeat"):
            self.assertIsNone(pick([dict(key=1,isolated=True)],**{flag:True}))

    def test_control_order(self):
        rows=[dict(step_id=i,tag=str(i)) for i in (1,-1,3)]
        for mode,expected in (("dep_yaml","13D-1"),("yaml_dep","13-1D"),("none","13"),
                              ("dep","13D"),("yaml","13-1")):
            result=overlay_steps(rows,dict(tag="D"),{-1},mode)
            self.assertEqual("".join(r["tag"] for r in result),expected)
            self.assertEqual([r["step_id"] for r in result],list(range(1,len(result)+1)))
        self.assertEqual(rows[1]["step_id"],-1)

    def test_ambiguous_yaml(self):
        for refs in (set(),{1,2}):
            with self.assertRaises(ValueError):
                overlay_steps([dict(step_id=1),dict(step_id=2)],{},refs,"none")


class Direction(TestCase):
    def test_reverse(self):
        from cdea_node_probe import node_history
        raw=("Name: n\nUnschedulable: false\nEvents:\n"
             " Normal NodeSchedulable 40s kubelet Node n status is now: NodeSchedulable\n"
             " Normal NodeNotSchedulable 90s kubelet Node n status is now: NodeNotSchedulable\n")
        self.assertEqual(node_history(raw,"n")["status"],"toward_enabled")
        self.assertEqual(node_history(raw.replace("false","true"),"n")["status"],"state_conflict")
