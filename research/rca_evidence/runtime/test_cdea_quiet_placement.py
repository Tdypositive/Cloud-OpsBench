"""No provider, benchmark labels or case identities."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from cdea_quiet_placement import MARKER, POLICY, advance, render, verify, scoped_witness
from asrs_scheduling import CORDON
from native_main_experiment import make_plan


class QuietPlacementTest(unittest.TestCase):
    def test_quiet_by_default_and_on_conflict(self):
        ledger = NS(entries=[dict(step=1, status="observed")], state={"conflicts":["pod"]})
        acquisition = NS(ledger=ledger)
        self.assertEqual(advance(acquisition, [], 5), "")
        self.assertEqual(advance(acquisition, [NS(step_id=1)], 5), "")
        self.assertEqual(render(None), "")

    def test_no_read_on_different_scope_or_ambiguous_node(self):
        candidate = NS(identity=CORDON+"@app/api",
                       conditions=dict(B="supported", M="supported", L="unknown", X="unknown"))
        info = dict(competition_scope_key=["ns","pod"],
                    displayed_removal_witnesses={CORDON:["n"]})
        ledger = NS(evaluated=[(candidate,info)], entries=[dict(step=1,status="observed")], state={})
        plan = dict(scope=["ns","pod"],node="n")
        self.assertEqual(scoped_witness(ledger,plan)[0],"app/api")
        self.assertIsNone(scoped_witness(ledger,dict(plan,scope=["other","pod"])))
        info["displayed_removal_witnesses"][CORDON].append("m")
        with patch("cdea_quiet_placement.owner_read",return_value=None), patch(
                "cdea_quiet_placement.opportunity",return_value=plan):
            self.assertEqual(advance(NS(ledger=ledger,registry={}),[NS(step_id=1)],4),"")

    def test_only_following_request_carries_the_notice(self):
        packet = dict(initiating_change="unknown")
        advice = [dict(trigger=POLICY, source_step=1, packet=packet)]
        steps = [dict(step_id=1,prompt="native"),dict(step_id=2,prompt="native"+render(packet))]
        verify(dict(steps=steps),advice)
        for invalid in (steps[:1], steps+[dict(step_id=3,prompt=MARKER)],
                        [steps[0],dict(step_id=2,prompt=MARKER+"changed")]):
            with self.assertRaises(ValueError):
                verify(dict(steps=invalid),advice)

    def test_reject_combined_interventions_before_freeze(self):
        for options in (dict(stateful_cdea=True),dict(focused_cdea=True),
                        dict(selected_arms=["native_cdea","native_asrs"])):
            with self.assertRaisesRegex(ValueError,"Quiet placement"):
                make_plan(None,[],quiet_placement=True,cohort_digest="",model="",temperature=0,
                          qwen=False,settings={},seed=0,
                          **(dict(selected_arms=["native_cdea"])|options))
