import json
from pathlib import Path
import sys
import unittest
from quiet_decision import schedule,MARKER,sha,REPO
from quiet_decision_score import outcome,score,value
from branch_ledger import Denied

sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
from runtime.core import OutputParser
from evaluation import prediction_scores


def draft(correct):
    preds=[dict(rank=i,root_cause="node_cordon_mismatch" if correct else "node_selector_mismatch",
                fault_object="app/x") for i in (1,2,3)]
    return "Action: Submit\nAction Input: "+json.dumps(dict(top_3_predictions=preds,
        key_evidence_summary="NodeSchedulable NodeNotSchedulable n0"))


def reply(text):
    return dict(text=text,finish_reason="stop",usage=dict(prompt_tokens=10,completion_tokens=9,
                total_tokens=19,completion_tokens_details=dict(reasoning_tokens=5)))


def judge(case,p):
    return prediction_scores([p],dict(root_cause="node_cordon_mismatch",fault_object="app/x"))


class Score(unittest.TestCase):
    def setUp(self):
        self.row=dict(case=("x","1"),plain="a",msg=MARKER+'{"node_observed":"n0"}',
                      history=dict(root_cause="node_selector_mismatch",fault_object="app/x"),
                      steps=["a","b"],n=3,start=2,prior_differences=[],
                      tools=("GetResources",),symptoms=("valid",))
        self.parser=OutputParser()

    def cell(self,text):
        return outcome(reply(text),self.row,lambda p:judge(None,p),self.parser)

    def test_score(self):
        r=self.cell(draft(True))
        self.assertEqual(r["status"],"right")
        self.assertTrue(r["event_named"] and r["both_named"] and r["node_named"])
        self.assertEqual(r["charged"],24)
        self.assertEqual(self.cell(draft(False))["status"],"wrong")

    def test_distinguish_continuation(self):
        for action,expected in [("SelectSymptom","symptom"),("GetResources","tool"),
                                ("Unknown","invalid"),("Submit","invalid")]:
            cell=self.cell("Action: "+action+'\nAction Input: {"symptom_id":"valid"}')
            self.assertEqual(cell["status"],expected)
            self.assertEqual(value(cell),0)
        self.assertIsNone(value(outcome(None,self.row,None,None)))

    def test_pair_order_and_missing(self):
        panel,bank,_=schedule([self.row,dict(self.row,plain="b")])
        replies=[dict(reply(draft(i>0)),prompt_sha256=bank[i][0]) for i in range(3)]
        scored=score(panel,bank,replies,judge,self.parser)
        self.assertEqual(scored["stats"]["all"],{"wrong_right":1,"missing_right":1})
        self.assertEqual(scored["case_weighted"]["matched"],1)
        with self.assertRaises(Denied):
            score(panel,bank,replies[::-1],judge,self.parser)

    def test_no_repair(self):
        self.assertEqual(self.cell(draft(True)+"\ntrailing")["status"],"invalid")
        self.assertEqual(self.cell("unparseable")["status"],"invalid")

    def test_independent_error_classification(self):
        from quiet_decision_score import diagnostic
        for text,kind in [(draft(True),"valid_submit"),(draft(False)+" trailing","shape_or_tail"),
                          ("Action: Submit","fields"),("Action: Submit\nAction Input: {}","summary"),
                          ("Action: SelectSymptom\nAction Input: {}","symptom_id")]:
            self.assertEqual(diagnostic(reply(text),self.row,self.parser)["reason"],kind)

    def test_standalone_never_scores(self):
        from quiet_decision_score import diagnostic
        body=draft(True).split("Action Input: ")[1]
        d=diagnostic(reply(body),self.row,self.parser,lambda p:judge(None,p))
        self.assertTrue(d["body_first_joint"])
        self.assertEqual(self.cell(body)["status"],"invalid")
        d=diagnostic(reply(draft(True)+" trailing"),self.row,self.parser)
        self.assertTrue(d["object_input"] and d["trailing_text"])
