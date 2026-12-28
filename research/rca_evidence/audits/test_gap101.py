from inspect import signature
from unittest import TestCase
from types import SimpleNamespace as NS
from test_state100 import setup,fmt
from test_evidence88 import empty,append,REG
from native_treatment import execute
import cdea_gap_decision as p


class Decisions(TestCase):
    def test_disabled_and_exclusive(self):
        self.assertIs(signature(execute).parameters["decision_gap"].default,False)
        for flags in [dict(decision_gap=1),dict(decision_gap=True),
                      dict(decision_gap=True,state_summary=True,address_guidance=True)]:
            with self.assertRaises(ValueError):
                execute(None,None,None,cdea=True,asrs=False,model=None,qwen=False,
                        temperature=0,settings=None,sdk=None,**flags)

    def test_real_offer_only(self):
        a=setup()
        l=a.ledger
        row=a.records[-1]
        view="\n".join(map(fmt,l.steps))
        note=p.rationale(l,l.steps,row,view,fmt)
        self.assertIn("workload coverage",note)
        self.assertNotIn("GetResources",note)
        self.assertFalse(p.rationale(l,l.steps,row,fmt(l.steps[0]),fmt))
        for reason in ("carry","unchanged","conflict","unresolved_tie"):
            self.assertFalse(p.rationale(l,l.steps,row|dict(reason=reason),view,fmt))
        l.state["conflicts"]=[1]
        self.assertFalse(p.rationale(l,l.steps,row,view,fmt))

    def test_shadow_renaming_and_order(self):
        def shadow(rows,**kw):
            l=empty()
            append(l,"GetResources","NAME READY AGE\n"+rows,namespace="n",resource_type="deployments",**kw)
            return p.earlier_check(l,REG)
        a=shadow("x 0/1 2m\ny 1/1 3m")
        self.assertTrue(a)
        self.assertEqual(a,shadow("other 1/1 3m\nz 0/1 2m"))
        for r in ["x 0/1 2m\ny 0/1 2m","x 0/0 2m","x ? 2m","x 0/1 2m\nx 1/1 3m"]:
            self.assertIsNone(shadow(r))
        self.assertIsNone(shadow("x 0/1 2m",label_selector="a=b"))

    def test_scoped_lifecycle(self):
        h=p.GapHistory()
        k=("c",("obj","now"),"L")
        for i,(verdict,flag,expected) in enumerate([
            ("unknown",{},"open"),("unknown",dict(blocked=[k]),"blocked"),
            ("unknown",dict(actionable=[k]),"actionable"),("unknown",{},"open"),
            ("conflict",{},"conflict"),("supported",{},"resolved"),
            ("unknown",dict(exhausted=[k]),"unavailable")]):
            h.update(i,{"c":{"L":verdict}},{"c":k[1]},**flag)
            self.assertEqual(h.current[k],expected)
        h.update(8,{"c":{"L":"unknown"}},{"c":["obj","later"]})
        self.assertEqual(h.current[k],"untracked")
        h.update(9,{},{},retired=[k])
        self.assertEqual(h.current[k],"superseded")
        with self.assertRaises(ValueError):
            h.update(10,{},{},blocked=[k],exhausted=[k])

    def test_order_guard(self):
        l=empty()
        rows=[dict(goals=[goal],refs=[1],check=dict(tool="read")) for goal in
              ("independent_state","service_impact")]
        advice=dict(frontier=rows,reason="offer")
        self.assertTrue(p.impact_first(l,advice))
        self.assertFalse(p.impact_first(l,advice|dict(reason="unresolved_tie")))
        rows[0]["refs"]=[2]
        self.assertFalse(p.impact_first(l,advice))


class FrozenPanel(TestCase):
    def test_blind_reproducible(self):
        from gap_panel101 import BASE,fixture,select,order
        t=fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
        g=fixture.read(BASE/"experiments/results/GAP_PAIRS101.json")["rows"]
        panel=select(t,g)
        for x in t:
            x.pop("correct")
            x.pop("family")
        for x in g:
            x.pop("probes")
        self.assertEqual(select(t,g),panel)
        self.assertEqual(len({r["group"] for r in panel}),10)
        self.assertEqual(sum(x["a"]==x["b"] for x in panel),2)
        schedule=order(panel)
        self.assertEqual(len(set(schedule)),40)
        self.assertTrue(all(schedule[i][2]!=schedule[i+20][2] for i in range(20)))
