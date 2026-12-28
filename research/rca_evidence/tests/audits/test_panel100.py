"""Registration and one-step scoring checks. No model invocation."""
from collections import Counter
import json
import unittest
from state_panel100 import BASE, select, order, documents, COUNT
from score_panel100 import redact
from branch_ledger import Denied


class RegisteredPanel(unittest.TestCase):
    def setUp(self):
        self.rows=json.loads((BASE/"experiments/results/STATE_GUIDANCE.json").read_text())["traces"]
        self.panel=select(self.rows)

    def test_assignment_and_reversal(self):
        self.assertEqual([r["trace"] for r in self.panel],[17,105,31,100,69,58,56,30,132,111])
        self.assertEqual(len({r["group"] for r in self.panel}),10)
        self.assertEqual(set(Counter(r["kind"] for r in self.panel).values()),{2})
        slots=order(self.panel)
        self.assertEqual(len(set(slots)),COUNT)
        for first,second in zip(slots[:20],slots[20:]):
            self.assertEqual(first[1],second[1])
            self.assertNotEqual(first[2],second[2])
        for r in self.panel:
            self.assertEqual(r["kind"]=="no_update",r["a"]==r["b"])

    def test_blind_selection(self):
        for row in self.rows:
            row.pop("correct")
            row.pop("family")
        self.assertEqual(select(self.rows[::-1]),self.panel)

    def test_reject_other_registration(self):
        with self.assertRaises(Denied):
            documents([{}]*40,"a"*40,"b"*64)

    def test_deidentified_action_equivalence(self):
        cells=[dict(trace=i,choice=("tool",v)) for i,v in [(1,"x"),(1,"y"),(1,"x"),(2,"y")]]
        cells.append(dict(trace=2,status="missing"))
        got=redact(cells)
        self.assertEqual([v.get("decision") for v in got],[1,2,1,1,None])
        self.assertFalse(any("choice" in r for r in got))

    def test_totals_and_repeats(self):
        from aggregate_panel100 import aggregate
        cells=[]
        for j,(rep,i,arm) in enumerate(order(self.panel)):
            row=self.panel[i]
            cells.append(dict(trace=row["trace"],index=j,kind=row["kind"],status="tool",
                              rep=rep+1,arm=arm,decision=1 if i else rep+1))
        stats=aggregate(cells)
        self.assertEqual(stats["summary"]["a"]["planned"],16)
        self.assertEqual(stats["silent"]["cases"],2)
        self.assertEqual(stats["all"]["decisions"]["within"]["changed"],2)
        self.assertEqual(stats["all"]["decisions"]["across"]["changed"],0)
        with self.assertRaises(ValueError):
            aggregate(cells[:-1])
