"""No provider, benchmark labels or case identities."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

from cdea_quiet_placement import (MARKER, POLICY, RETENTION_POLICY, advance, after_symptom,
                                  render, verify, scoped_witness)
from asrs_scheduling import CORDON
from native_main_experiment import make_plan, frozen_cdea_policy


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

    def test_retention_needs_the_immediately_preceding_delivery(self):
        packet = dict(initiating_change="unknown")
        records = [dict(trigger=POLICY, source_step=3, packet=packet)]
        notice = render(packet)
        step = dict(action_type="internal", action_name="SelectSymptom", error=None,
                    prompt="original"+notice, step_id=4)
        def project(**changes):
            return after_symptom([NS(**(step | changes))], records, "new")
        self.assertEqual(project(), notice)
        for delta in (dict(error="invalid"), dict(step_id=5), dict(action_name="Other"),
                      dict(action_type="invalid"), dict(action_type="tool"),
                      dict(prompt="no prior delivery"), dict(prompt=MARKER+"altered")):
            self.assertEqual(project(**delta), "")
        for bad in ([], [dict(records[0], trigger="other")], [dict(records[0], packet=None)]):
            self.assertEqual(after_symptom([NS(**step)], bad, "new"), "")
        self.assertEqual(after_symptom([NS(**step)], records, "new"+notice), "")

    def test_verify_one_repeat_and_no_stale_carry(self):
        packet = dict(initiating_change="unknown")
        records = [dict(trigger=POLICY, source_step=1, packet=packet)]
        notice = render(packet)
        choice = dict(action_type="internal", action_name="SelectSymptom", error=None)
        steps = [dict(step_id=1,prompt="read"), dict(choice,step_id=2,prompt="first"+notice),
                 dict(choice,step_id=3,prompt="second"+notice), dict(step_id=4,prompt="next")]
        verify(dict(steps=steps), records, retain_after_symptom=True)
        with self.assertRaises(ValueError):
            verify(dict(steps=steps), records)
        for idx,change in ((1,dict(error="bad")), (2,dict(prompt="missing")),
                           (2,dict(prompt=notice*2)), (3,dict(prompt=notice))):
            changed = list(steps)
            changed[idx] = dict(steps[idx], **change)
            with self.assertRaises(ValueError):
                verify(dict(steps=changed), records, retain_after_symptom=True)

    def test_explicit_mode_and_distinct_policy(self):
        with self.assertRaisesRegex(ValueError,"Symptom retention"):
            make_plan(None, [], retain_after_symptom=True, cohort_digest="",model="",
                      temperature=0, qwen=False,settings={},seed=0)
        plan = dict(quiet_placement=True)
        self.assertEqual(frozen_cdea_policy(plan, True), POLICY)
        plan.update(retain_after_symptom=True)
        self.assertEqual(frozen_cdea_policy(plan, True), RETENTION_POLICY)
        self.assertIsNone(frozen_cdea_policy(plan, False))

    def test_plan_binds_option_without_changing_legacy_default(self):
        import native_main_experiment as main
        kwargs = dict(cohort_digest="f"*64, model="offline", temperature=0, qwen=False,
                      settings=dict(tools=10, models=10, diagnostic_tokens=100, review_tokens=100),
                      selected_arms=["native_baseline","native_cdea"], seed=0, quiet_placement=True)
        with patch.object(main,"revision",return_value="revision"), \
                patch.object(main,"case_fingerprint",return_value={}), \
                patch.object(main,"native_source_fingerprint",return_value="agent"), \
                patch.object(main,"research_source_fingerprint",return_value="research"), \
                patch.object(main,"PROTOCOL") as protocol:
            protocol.read_bytes.return_value = b"offline"
            old = make_plan(None, ["case"], **kwargs)
            new = make_plan(None, ["case"], retain_after_symptom=True, **kwargs)
            self.assertNotIn("retain_after_symptom", old)
            self.assertEqual(old, make_plan(None, ["case"], retain_after_symptom=False, **kwargs))
            self.assertNotEqual(old["plan_id"], new["plan_id"])
            self.assertEqual(new, main.verify_plan(None, new))
            with self.assertRaises(ValueError):
                main.verify_plan(None, dict(new, retain_after_symptom=False))
