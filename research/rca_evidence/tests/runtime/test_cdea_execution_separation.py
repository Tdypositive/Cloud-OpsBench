"""Real CDEA planning and execution with inert, recorded schema fixtures."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from cdea import Action, Branch, Question, select
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
import test_cdea_diagnostic_goals as fixtures


class ExecutionSeparationTests(unittest.TestCase):
    def test_immutable_decision_across_limits(self):
        # Same lead, same two competitors; one test requires a dependency.
        q = Question("distinguish", (
            Branch("single", frozenset({"s"}), "B", condition_targets=frozenset("B")),
            Branch("joint", frozenset({"m", "l"}), "M/L", True, frozenset("ML"),
                   frozenset({("lead","other"),("lead","third")}))))
        actions = [Action("a-scope", frozenset("s")), Action("b-mechanism", frozenset("m")),
                   Action("c-link", frozenset("l"), frozenset("m"))]
        plan = lambda count: select(q, set(), actions, set(), count, "cdea", quality_first=True)
        full = plan(30)
        self.assertEqual(full["selected"], "b-mechanism")
        self.assertEqual(full["nominal_calls_to_branch"], 2)
        for quota in (None, 0, 1, 2, 5):
            self.assertEqual(plan(quota), full)

    def run_native(self, limit, models):
        fixture = fixtures.PlacementQuestionTests()
        fixture.setUp()
        ledger = OnlineLedger("boutique")
        ledger.append(fixture.ledger.steps[0])
        registry = dict(fixture.registry, GetAlerts=NS(args_schema=None))
        calls = []

        def execute(tool, args):
            calls.append((tool, args))
            raw = fixture.label_raw if args.get("show_labels") else fixture.wide_raw
            return {"error":None, "observation":raw}

        def append(ledger, tool, args, raw, error):
            ledger.append(NS(step_id=-len(ledger.entries), action_type="tool", action_name=tool,
                             action_input=args, observation=raw, error=error))

        tools = ChargedNativeTools(NS(execute=execute), limit)
        acquisition = NativeCDEA(ledger, tools, registry, None, {})
        with patch.dict(sys.modules, {"shared_gap_loop":NS(append_observation=append)}):
            view = acquisition.recovery_frontier()
            projected = ledger.project(acquisition, models, {"explain_network_scope_and_mechanism"})
            state_hash = ledger.frames[-1]["state_hash"]
            acquisition.advance(models)
        self.assertEqual(len(calls), tools.calls)
        self.assertEqual(len(ledger.entries), 1 + len(calls))
        self.assertTrue(all(e["status"] == "observed" for e in ledger.entries))
        return (view, projected, state_hash), acquisition.records, calls

    def test_plan_first_dispatch_only_at_execution_boundary(self):
        expected, records, calls = self.run_native(20, 10)
        self.assertEqual(len(calls), 2)
        self.assertEqual(len(records[0]["question_batch"]), 2)
        for limit, models, performed in ((0,10,0), (1,10,1), (2,10,2), (20,0,0)):
            with self.subTest(limit=limit, models=models):
                projected, actual, dispatched = self.run_native(limit, models)
                self.assertEqual(projected, expected)
                self.assertEqual(dispatched, calls[:performed])
                self.assertEqual(len(actual), min(2, performed+1))
                for row, full in zip(actual, records):
                    for key in ("decision","selected_basis","diagnostic_question","question_batch"):
                        self.assertEqual(row[key], full[key])
                if performed < 2:
                    denied = actual[-1]
                    self.assertEqual(denied["status"], "execution_limit")
                    self.assertEqual(denied["execution_limit"]["action"]["tool"], calls[performed][0])
                    self.assertEqual(denied["execution_limit"]["action"]["arguments"], calls[performed][1])
                    self.assertIsNone(denied["read"])
                    self.assertNotIn("actual_diagnostic_effect", denied)
                    self.assertNotIn("candidate_read_outcome", denied)

    def test_denied_native_attempt_does_not_enter_evidence_hooks(self):
        from native_treatment import ExecutionHooks
        from unittest.mock import Mock
        hooks = Mock()
        executor = Mock()
        charged = ChargedNativeTools(executor, 0)
        boundary = ExecutionHooks(hooks)
        action = {"namespace":"ns", "name":"demo"}
        denied = charged.execute("Read", action)
        step = NS(action_type="tool", action_name="Read", action_input=action,
                  step_id=3, error=denied["error"])
        self.assertIs(boundary.after_action(NS(), step), step)
        self.assertEqual(boundary.limits, [dict(status="execution_limit",resource="tools",
                                               step=3,tool="Read",arguments=action)])
        self.assertEqual(charged.calls, 0)
        executor.execute.assert_not_called()
        hooks.after_action.assert_not_called()
        step.error = "real read failed"
        boundary.after_action(NS(), step)
        hooks.after_action.assert_called_once()

    def test_restored_v31_advisor_does_not_suppress_or_prompt_submit(self):
        # Isolate restored runtime imports from all other unit tests.
        import subprocess
        program = """
import json
from pathlib import Path
from types import SimpleNamespace as NS
from adapters import engine, REPO
from advisor_plan import validator_advice
from test_advisor_plan import State, Describe
from test_asrs_performance import PerformanceTest
with engine(REPO) as runtime, validator_advice(None, {}, observable=True):
    registry = {"DescribeResource": NS(args_schema=Describe)}
    state = State({"namespace":"demo"}, [
        NS(step_id=1, action_type="tool", action_name="GetAlerts", action_input={},
           observation=json.dumps(PerformanceTest().numeric_sample()), error=None)])
    def render(limit):
        advisor = runtime.kernel.r.BudgetAdvisor(NS(build=lambda _: "base"), registry,
                                                 NS(remaining=limit), "cdea")
        return advisor.build(state), advisor.records
    prompt, records = render(20)
    assert "DescribeResource" in prompt and records[-1]["recommended"]
    assert render(0) == render(1) == (prompt, records)
"""
        subprocess.run([sys.executable, "-c", program], check=True, cwd=Path(__file__).parent)
