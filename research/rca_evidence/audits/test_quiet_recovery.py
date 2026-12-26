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

    def test_horizon_keeps_wrong_submit_and_separates_missing_from_bare(self):
        from quiet_recovery_score import summarize
        row = dict(case=("x","1"),msg=MARKER+'{"node_observed":"n0"}',
                   history=dict(root_cause="node_selector_mismatch",fault_object="app/x"),
                   tools=(),symptoms=("valid",))
        raw = draft(True).split("Action Input: ")[-1]
        paths = [dict(pair=1,branch="a",row=row,plain=None,actions=["submit"],last=reply(draft(False))),
                 dict(pair=1,branch="b",row=row,plain="fix",actions=["bare"],last=reply(raw))]
        bank,_ = schedule(paths)
        replies = [dict(reply(raw),prompt_sha256=sha("fix"))]
        partial = summarize(paths,bank,replies,OutputParser(),judge)
        self.assertEqual(partial["totals"]["bare_N_to_R"],{"invalid_missing":1})
        replies.append(dict(reply(draft(False)),prompt_sha256=sha("fix"+REMINDER)))
        result = summarize(paths,bank,replies,OutputParser(),judge)
        self.assertEqual(result["totals"]["R_a_to_b"],{"wrong_wrong":1})
        self.assertTrue(result["paths"][0]["N"]["carried"])
        self.assertTrue(result["paths"][1]["N"]["same_ranking_as_body"])
        self.assertFalse(result["paths"][1]["R"]["same_cause_as_body"])
        self.assertEqual(result["costs"]["N"]["tokens"],19)
        with self.assertRaises(Denied):
            summarize(paths,bank,replies[::-1],OutputParser(),judge)
