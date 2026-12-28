"""Guard the source and timing distinctions independently of development labels."""
import unittest

from placement_window84 import pod_age, created, gap, closing_change
from placement_sources84 import controls


class Receipts(unittest.TestCase):
    rs = ("Name: r\nNamespace: ns\nControlled By: Deployment/a\nEvents:\n"
          " Normal SuccessfulCreate 81s replicaset-controller Created pod: p.x\n")
    table = "NAME READY STATUS RESTARTS AGE\np.x 0/1 Pending 0 71s\n"

    def test_inconsistent_displayed_ages(self):
        age = pod_age(self.table, "p.x")
        ctrl = created(self.rs,"ns","r","a","p.x")
        self.assertEqual(gap(ctrl,age), [8,12])
        self.assertEqual(gap(age,ctrl), [-12,-8])
        for bad in (None,[9,8],[True,3],[]):
            self.assertIsNone(gap(age,bad))

    def test_exact_pending_pod(self):
        for bad in (None,"",self.table+"p.x 0/1 Pending 0 70s\n",
                    self.table.replace("Pending","Running"),self.table.replace("71s","bad"),
                    self.table.replace("p.x","p.x1"),self.table.replace(" 0 "," 1 ")):
            self.assertIsNone(pod_age(bad,"p.x"))

    def test_scope_and_ambiguity(self):
        for bad in (None,"",self.rs.replace("ns","new"),self.rs.replace("Deployment/a","Deployment/b"),
                    self.rs.replace("Name: r","Name: rr"),self.rs.replace("p.x","p.x1"),
                    self.rs.replace("p.x","p-x"),self.rs.replace("81s","81s (x2 over 2m)"),
                    self.rs+" Normal SuccessfulCreate 82s replicaset-controller Created pod: p.x",
                    self.rs+"\nNamespace: other",self.rs.replace("Events:","Notes:")):
            self.assertIsNone(created(bad,"ns","r","a","p.x"))


class Windows(unittest.TestCase):
    def run_pair(self, x, y, **overrides):
        kwargs = dict(nodes=["n","m","b"], final={"x":["n","b"],"y":["m","b"]},
                      candidates=["x","y"],ready=[0,1],attempt=[9,10],
                      changes=[("x",["n"],x),("y",["m"],y)],complete=True)
        result = closing_change(**(kwargs | overrides))
        self.assertEqual(result["incident_link"], "unknown")
        return result

    def test_flip_without_changing_terminal_constraints(self):
        for pair in (["x","y"],["y","x"]):
            self.assertEqual(self.run_pair([3,4],[6,7],candidates=pair)["last_loss"],"y")
            self.assertEqual(self.run_pair([6,7],[3,4],candidates=pair)["last_loss"],"x")

    def test_preexisting_and_partial(self):
        self.assertEqual(self.run_pair([-5,-4],[-3,-2])["status"],"blocked_at_entry")
        self.assertEqual(self.run_pair([-5,-4],[2,3])["last_loss"],"y")
        self.assertEqual(self.run_pair([-5,-4],[1,3])["status"],"unknown")

    def test_closed_intervals(self):
        for y in ([3,5],[4,7],[7,9],[8,11]):
            self.assertEqual(self.run_pair([2,4],y)["status"],"unknown")
        self.assertEqual(self.run_pair([2,4],[11,12])["status"],"conflict")

    def test_wrong_target_and_duplicate(self):
        for changes in ([("x",["m"],[1,2])],[("y",["m","m"],[3,4])],
                        [("x",["n"],[2,3])]*2, [("z",["m"],[1,2])]):
            self.assertEqual(self.run_pair(None,None,changes=changes)["status"],"conflict")

    def test_partial_domain_or_clock(self):
        for kwargs in (dict(complete=False),dict(nodes=["n","b"]),dict(ready=[1,9]),
                       dict(candidates=["x","x"]),dict(changes=[]),dict(ready=[False,1]),
                       dict(final={"x":["n","b","m"],"y":["b"]})):
            self.assertEqual(self.run_pair([2,3],[4,5],**kwargs)["status"],"unknown")

    def test_rename_and_order(self):
        for a,b in (("a","z"),("q","p")):
            domain = dict(nodes=["n","m","k"],blocked={a:["n"],b:["m","k"]})
            result = controls(domain,[a,b])
            self.assertEqual(len(result),7)
            self.assertEqual(set(result.values()),{8})
