"""Recovery uses only current observation-bound validator offers."""
from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from pydantic import BaseModel
from cdea_actions import Check
from diagnostic_progress import (plan_recovery_offer, bind_recovery_hook,
                                 current_recovery_offer, progress_mode, guidance)


class Args(BaseModel):
    name: str


def step(i, name, kind="invalid", error="failed", observation=None):
    return SimpleNamespace(step_id=i, action_name="ReadObserved", action_input={"name":name},
                           action_type=kind, error=error, observation=observation)


def candidate(name, refs=(1,)):
    check=Check("validator_read","ReadObserved",{"name":name})
    goal=frozenset({check.signature})
    return replace(check,read_groups=((goal,goal),),evidence_refs=refs)


class RecoveryPlanTests(unittest.TestCase):
    def setUp(self):
        self.state=SimpleNamespace(metadata={"namespace":"example"}, history=[
            step(1,"anchor","tool",None,"observed data"),step(2,"failed"),step(3,"failed")])
        self.registry={"ReadObserved":SimpleNamespace(args_schema=Args)}

    def plan(self, checks, remaining=4, strategy="cdea"):
        return plan_recovery_offer(self.state,("current evidence gap", checks,[1]),
                                   self.registry,remaining,strategy)

    def test_novel_anchored_read_only(self):
        result=self.plan([candidate("anchor"),candidate("failed"),candidate("fresh"),
                          candidate("unbound",(999,)),Check("flat","ReadObserved",{"name":"flat"})])
        self.assertEqual(result["eligible"],1)
        self.assertEqual(result["wire"]["arguments"],{"name":"fresh"})

    def test_joint_batch_not_shortcut_after_filtering(self):
        a,b=candidate("fresh"),candidate("failed")
        batch=frozenset({a.signature,b.signature})
        result=self.plan([replace(a,read_groups=((batch,batch),)),
                          replace(b,read_groups=((batch,batch),))])
        self.assertEqual(result["status"],"no_reachable_read")

    def test_joint_batch_reachable_independent_of_quota(self):
        a,b=candidate("fresh"),candidate("other")
        batch=frozenset({a.signature,b.signature})
        checks=[replace(x,read_groups=((batch,batch),)) for x in (a,b)]
        self.assertEqual(self.plan(checks,1),self.plan(checks,2))
        self.assertEqual(self.plan(checks,2)["status"],"selected")
        self.assertEqual(self.plan(checks,0),self.plan(checks,2))

    def test_bad_schema_or_unknown_tool_refused(self):
        bad=replace(candidate("fresh"),arguments={"unexpected":"value"})
        wrong=replace(candidate("fresh"),tool="Unregistered")
        self.assertEqual(self.plan([bad,wrong])["status"],"no_unattempted_admitted_read")

    def test_dispatch_hook_replans_from_current_model_state_and_budget(self):
        planned=("current evidence gap",[candidate("fresh")],[1])
        hook=SimpleNamespace(registry=self.registry,tools=SimpleNamespace(remaining=4),
                             settings=SimpleNamespace(acquisition="direct_fill"))
        factory=bind_recovery_hook(lambda: hook)
        with patch("advisor_plan.current_choices",return_value=planned) as build:
            with progress_mode("planned_guidance"):
                self.assertEqual(current_recovery_offer(self.state)["status"],"no_current_advisor_offer")
                self.assertIs(factory(),hook)
                offer=current_recovery_offer(self.state)
                build.assert_called_once_with(self.state,self.registry,None)
                self.assertEqual(offer["status"],"selected")
                self.assertIn('"name": "fresh"',guidance("prompt",{"reason":"repeated_unparsed_output"},offer))
                self.state.history.append(step(4,"fresh"))
                self.assertEqual(current_recovery_offer(self.state)["status"],"no_unattempted_admitted_read")
                hook.tools.remaining=0
                self.assertEqual(current_recovery_offer(self.state)["status"],"no_unattempted_admitted_read")
                with self.assertRaises(RuntimeError):
                    factory()
            self.assertEqual(current_recovery_offer(self.state)["status"],"no_current_advisor_offer")
            factory()
            self.assertEqual(current_recovery_offer(self.state)["status"],"no_current_advisor_offer")
