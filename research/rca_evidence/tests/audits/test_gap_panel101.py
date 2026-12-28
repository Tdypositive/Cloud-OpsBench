import unittest
from aggregate_gap_panel101 import analyze
from gap_panel101 import BASE,fixture,select,order


class Metrics(unittest.TestCase):
    def setUp(self):
        self.panel=select(fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"],
                          fixture.read(BASE/"experiments/results/GAP_PAIRS101.json")["rows"])
        self.rows=[dict(index=j,trace=self.panel[i]["trace"],kind=self.panel[i]["kind"],
                        rep=r+1,arm=a,status="tool",decision=1)
                   for j,(r,i,a) in enumerate(order(self.panel))]

    def test_two_changes_same_case(self):
        for x in self.rows:
            x["added"]=int(x["trace"]==self.rows[0]["trace"] and x["arm"]=="b")
        self.assertFalse(analyze(self.rows)["primary"]["signal"])

    def test_replicated(self):
        for x in self.rows:
            x["added"]=int(x["trace"]==self.panel[x["rep"]-1]["trace"] and x["arm"]=="b")
        result=analyze(self.rows)["primary"]
        self.assertTrue(result["signal"])
        self.assertEqual(result["delta"],0.125)

    def test_missing_and_controls(self):
        for x in self.rows:
            x["added"]=int(x["kind"]=="no_update" and x["arm"]=="b")
        self.rows[0]["status"]="missing"
        res=analyze(self.rows)["primary"]
        self.assertFalse(res["complete"])
        self.assertEqual(res["delta"],0)
        with self.assertRaises(ValueError):
            analyze(self.rows[:-1])
