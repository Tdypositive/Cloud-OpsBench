from copy import deepcopy
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from cdea_supplement import Supplements, expected_impact
from test_lifecycle104 import wire


def row(axis, *, candidate="candidate", scope=("object", "operation"), verdict="supported"):
    return dict(candidate=candidate, scope=list(scope), axis=axis, status="resolved",
                verdict=verdict, refs=[1])


def target(axis):
    t = dict(candidate="candidate", scope=("object","operation"), axis=axis)
    w = wire("item")
    return (dict(targets=[t], checks=[w], key=("Inspect",'{"name":"item"}')),
            dict(t, status="actionable", verdict="unknown", checks=[w]))


class Impact(TestCase):
    def test_symmetric_joint_support(self):
        for axis, partner in ("BM","MB"):
            choice, gap = target(axis)
            self.assertFalse(expected_impact(choice, [gap]))
            out = expected_impact(choice, [gap, row(partner)])
            self.assertEqual(out[0]["prerequisites"], {partner:[1]})
            self.assertEqual(out[0]["supports"], wire("item")["supports"])
            self.assertEqual(out[0]["challenges"], wire("item")["challenges"])

    def test_specific_source(self):
        choice, gap = target("B")
        for other in (row("M",candidate="rival"), row("M",scope=("elsewhere",)),
                      row("M",verdict="refuted"), dict(row("M"), refs=[]),
                      dict(row("M"),status="conflict")):
            self.assertFalse(expected_impact(choice, [gap, other]))

    def test_link_requires_joint_support(self):
        choice, gap = target("L")
        self.assertFalse(expected_impact(choice,[gap,row("M")]))
        self.assertFalse(expected_impact(choice,[gap,row("B")]))
        self.assertEqual(expected_impact(choice,[gap,row("B"),row("M")])[0]["decision"],"local_link")

    def test_unverified_target_or_stale_wire(self):
        choice, gap = target("B")
        for modified in (dict(gap,status="resolved"), dict(gap,checks=[wire("other")])):
            self.assertFalse(expected_impact(choice,[modified,row("M")]))
        x, gap = target("X")
        self.assertFalse(expected_impact(x,[gap,row("B"),row("M")]))

    def test_invariant_to_order_and_name(self):
        choice, gap = target("B")
        for name in ("a", "z"):
            choice["targets"][0]["candidate"] = gap["candidate"] = name
            rows = [gap,row("M",candidate=name),row("M",candidate="rival")]
            forward = expected_impact(choice,rows)
            self.assertEqual(forward, expected_impact(choice,reversed(rows)))
            self.assertEqual(forward[0]["candidate"],name)

    def test_shared_read_retains_only_grounded_predictions(self):
        choice, gap = target("B")
        choice["targets"].append(dict(choice["targets"][0],candidate="other"))
        choice["checks"] *= 2
        view = [gap,dict(gap,candidate="other"),row("M",candidate="other")]
        before = deepcopy(view)
        self.assertEqual([p["candidate"] for p in expected_impact(choice,view)],["other"])
        self.assertEqual(view,before)

    def test_selection_cannot_query_or_change_original_plan(self):
        choice, gap = target("B")
        ledger = NS(entries=[dict(step=2,status="observed")], actions=[dict(delta=dict(kind="fresh"))],
                    gap_history=NS(snapshot=lambda:[gap]))
        acc = NS(ledger=ledger, registry={}, records=[dict(reason="no_admissible_check",packet=None,frontier=[])])
        last = NS(step_id=2,error=None,action_type="tool")
        with patch("cdea_supplement.choose",return_value=(choice,"selected")):
            direct = Supplements().plan(acc,last,"visible",lambda s:"visible")
            sel = Supplements(selective=True)
            sel.after_native(acc,last,"visible",lambda s:"visible")
            self.assertEqual(direct["reason"],"selected")
            self.assertEqual(sel.events[0]["reason"],"no_grounded_joint_or_link_change")
            self.assertFalse(sel.render())
            ledger.gap_history.snapshot=lambda:[gap,row("M")]
            keep=sel.plan(acc,last,"visible",lambda s:"visible")
            self.assertTrue(keep.pop("expected"))
            self.assertEqual(keep,direct)
