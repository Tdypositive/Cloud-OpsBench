import json
import unittest
from branch_ledger import Denied
from quiet_recovery import schedule, REMINDER, sha
from test_quiet_decision_score import OutputParser, draft, reply, judge, MARKER


class Recovery(unittest.TestCase):
    def test_blind_pairs_do_not_include_terminal_paths(self):
        paths = [dict(plain=None), dict(plain="alpha"), dict(plain="beta")]
        bank,batch = schedule(paths)
        self.assertEqual(len(batch),4)
        self.assertEqual(schedule([dict(x,history="ignored") for x in paths[::-1]]), (bank,batch))
        messages = [x["messages"][0]["content"] for x in batch]
        self.assertEqual(messages,[p for _,p in bank])
        self.assertEqual(messages[0]+REMINDER, messages[1])
        self.assertEqual(messages[3]+REMINDER, messages[2])

    def test_no_repeat_or_preexisting_reminder(self):
        self.assertEqual(len(schedule([dict(plain="x")]*2)[0]),2)
        with self.assertRaises(Denied):
            schedule([dict(plain="x"+REMINDER)])

    def test_invalid_body_is_not_visible_in_following_history(self):
        from runtime.core import CaseState
        from harness.harness import CloudOpsHarness
        from harness.context import ContextBuilder
        from types import SimpleNamespace as NS
        text = draft(True).split("Action Input: ")[-1]
        state = CaseState("x","boutique","test",current_step=4)
        harness = CloudOpsHarness(NS(build=lambda _: "p"),NS(generate=lambda _: dict(text=text)),
                                  OutputParser(),None,None,None)
        step = harness._run_agent_step(state)
        self.assertEqual(step.action_type,"invalid")
        self.assertEqual(step.raw_model_output,text)
        self.assertEqual(ContextBuilder._format_step(step),
                         "Step 5\nError: Expected exactly one Action and Action Input block")
        self.assertNotIn(text,ContextBuilder._format_step(step))
