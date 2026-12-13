import unittest
import json
from copy import deepcopy
from types import SimpleNamespace as NS

from candidate_checkpoint import checkpoint, comparison
from evidence_span_handles import MAX_OPTIONS, bind_handle, menu_line, offer_spans
from semantic_fact_proposals import evaluate_thought, MARKER, parse_protocol
from semantic_fact_state import PROMPT_MARKER
from semantic_fact_shadow import SemanticShadow
from test_semantic_fact_shadow import Ledger, step


class CandidateCheckpointTest(unittest.TestCase):
    def setUp(self):
        self.ledger=Ledger()
        self.ledger.add(-2, "actual response slow")
        self.visible={-2:(self.ledger.entries[0],self.ledger.raw(-2))}
        self.spans=offer_spans(self.visible,[])
        self.handle=next(iter(self.spans))
        self.row=["app/sample","timeout","M","supports",self.handle,"possible timeout"]

    def test_prompt_and_empty(self):
        self.assertEqual(checkpoint({},[]),"")
        msg=checkpoint(self.visible,[])
        self.assertIn(PROMPT_MARKER,msg)
        self.assertIn(menu_line(self.spans),msg)
        self.assertIn(MARKER+"[]\n",msg)
        self.assertNotIn('supports",0',msg)
        self.assertNotIn("unique verbatim excerpt",msg)
        self.assertEqual(parse_protocol(MARKER+"[]"),("explicit_empty",[]))

    def test_verified_binding_corrupt_input_and_old_zero(self):
        def evaluate(row, spans=self.spans):
            return evaluate_thought(MARKER+json.dumps([row]),self.visible,spans)
        claim=evaluate(self.row)["proposals"][0]
        self.assertEqual(claim["status"],"citation_bound_semantics_unverified")
        self.assertEqual(claim["citations"][0]["ref"],-2)
        self.assertEqual(claim["citations"][0]["quote"],"actual response slow")
        for idx,val in [(4,0),(4,True),(4,"ev_"+"0"*20),(2,"bad"),(3,"bad")]:
            row=self.row.copy()
            row[idx]=val
            self.assertTrue(evaluate(row)["rejected"])
        legacy=["app/sample","timeout","M","supports",-2,"response slow","possible timeout"]
        self.assertEqual(evaluate(legacy)["rejected"],["invalid_span_reference"])
        self.assertEqual(len(evaluate(legacy,None)["proposals"]),1)
        original=["app/sample","timeout","M","supports",0,"response slow","possible timeout"]
        self.assertEqual(evaluate(original)["rejected"],["invalid_span_reference"])
        self.assertEqual(evaluate(original,None)["rejected"],["unbound_citation"])

    def test_stale_invisible_duplicate_or_tampered_spans_fail_closed(self):
        record=deepcopy(self.spans)
        self.assertIsNone(bind_handle(self.handle,{},record))
        self.assertIsNone(bind_handle(self.handle,self.visible,{}))
        record[self.handle]["quote"]="invented"
        self.assertIsNone(bind_handle(self.handle,self.visible,record))
        changed=Ledger()
        changed.add(-2,"different response")
        replacement={-2:(changed.entries[0],changed.raw(-2))}
        self.assertNotEqual(next(iter(offer_spans(replacement,[]))),self.handle)
        self.assertIsNone(bind_handle(self.handle,replacement,self.spans))
        self.ledger.add(-3,"different response")
        conflicted={**self.visible,-3:(self.ledger.entries[-1],self.ledger.raw(-3))}
        self.assertFalse(offer_spans(conflicted,[]))
        self.assertIsNone(bind_handle(self.handle,conflicted,self.spans))
        self.ledger.add(-4,"double toy\ndouble toy")
        dup={-4:(self.ledger.entries[-1],self.ledger.raw(-4))}
        self.assertEqual(offer_spans(dup,[]),{})

    def test_bounded_and_revision_stable(self):
        for i in range(1,12):
            self.ledger.add(i,"failure on public test input "+str(i))
            self.ledger.entries[-1]["args"]={"object":str(i)}
        visible={e["step"]:(e,self.ledger.raw(e["step"])) for e in self.ledger.entries}
        offer=offer_spans(visible,[])
        self.assertEqual(len(offer),MAX_OPTIONS)
        self.assertEqual(next(iter(offer.values()))["ref"],11)
        self.assertEqual(offer,offer_spans(visible,[]))
        self.assertLessEqual(max(map(len,(m["quote"] for m in offer.values()))),112)

    def test_shadow_accepts_only_ids_present_in_actual_prompt(self):
        shadow=SemanticShadow(NS(parse=lambda t:dict(type="tool",thought=t)))
        automatic=[dict(ref=-2,tool="Read",arguments={"object":"sample"},observation="actual response slow")]
        with self.assertRaises(ValueError):
            shadow.capture(4,"missing menu",self.ledger,[],automatic,spans=self.spans)
        msg=checkpoint(self.visible,[],self.spans)
        shadow.capture(4,msg,self.ledger,[],automatic,spans=self.spans)
        row=shadow.consume(NS(step_id=4,prompt=msg,raw_model_output=MARKER+json.dumps([self.row])))
        self.assertEqual(len(row["proposals"]),1)
        shadow.capture(5,"no offer",self.ledger,[],automatic,spans={})
        row=shadow.consume(NS(step_id=5,prompt="no offer",raw_model_output=MARKER+json.dumps([self.row])))
        self.assertEqual(row["rejected"],["unbound_citation"])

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
