import unittest
import json
from candidate_checkpoint import checkpoint, comparison
from semantic_fact_proposals import evaluate_thought, MARKER
from semantic_fact_state import PROMPT_MARKER
from test_semantic_fact_shadow import Ledger


class CandidateCheckpointTest(unittest.TestCase):
    def setUp(self):
        ledger = Ledger()
        ledger.add(-2, "actual response slow")
        self.visible = {-2: (ledger.entries[0], ledger.raw(-2))}
        self.row = ["app/sample","timeout","M","supports",-2,"response slow","possible timeout"]

    def test_prompt_and_empty(self):
        self.assertEqual(checkpoint({},[]),"")
        msg=checkpoint(self.visible,[])
        self.assertIn(PROMPT_MARKER,msg)
        self.assertIn('[-2,"Read"]',msg)
        self.assertIn(MARKER+"[]\n",msg)
        self.assertNotIn("actual response slow",msg)

    def test_binding(self):
        def evaluate(row):
            return evaluate_thought(MARKER+json.dumps([row]),self.visible)
        claim=evaluate(self.row)["proposals"][0]
        self.assertEqual(claim["status"],"citation_bound_semantics_unverified")
        self.assertEqual(claim["citations"][0]["ref"],-2)
        for index,value in [(4,4),(4,True),(5,"invented"),(2,"bad"),(3,"bad")]:
            row=self.row.copy()
            row[index]=value
            self.assertTrue(evaluate(row)["rejected"])
        self.assertTrue(evaluate(self.row[:-1])["rejected"])

    def test_distinct_evidence(self):
        claims={}
        state={"semantic":{"H_proposed":claims},"V":{}}
        for i in (1,2):
            h="timeout@app/"+str(i)
            state["V"][h]={"M":"unknown"}
            claims[h]=dict(canonical_identity=h,canonical_status="mapped",
                edges=[dict(condition="M",direction="supports",citations=[dict(ref=i)])])
        before=json.dumps(state)
        self.assertEqual(len(comparison(state)["rows"]),2)
        self.assertEqual(json.dumps(state),before)
        state["V"][h]["M"]="refuted"
        self.assertIsNone(comparison(state))
