import hashlib
import unittest
from semantic_fact_proposals import admit
from semantic_fact_state import TentativeState, extraction_prompt, PROMPT_MARKER


def source(ref,raw,args=None,status="observed"):
    return dict(step=ref,tool="Read",args=args or {"target":"example"},status=status,error=None,
                observation_sha256=hashlib.sha256(raw.encode()).hexdigest()),raw


def proposal(ref,raw,entry):
    p=dict(object="example",mechanism="timeout",interpretation="possible setting",
           condition="M",direction="supports",citations=[dict(ref=ref,quote=raw)])
    result,error=admit(p,{ref:(entry,raw)})
    assert error is None
    return result


class TentativeTests(unittest.TestCase):
    def test_no_initial_prompt_and_allowed_refs(self):
        self.assertEqual(extraction_prompt({}),"")
        p=extraction_prompt({-2:None,3:None})
        self.assertIn(PROMPT_MARKER,p)
        self.assertIn("[-2,3]",p)
        self.assertIn("tentative",p)

    def test_deduplicate_and_preserve_unknown(self):
        e,raw=source(1,"timeout = 100")
        p=proposal(1,raw,e)
        t=TentativeState()
        t.update([p,p])
        v=t.project([e])
        self.assertEqual(v["active_proposals"],1)
        self.assertEqual(len(v["F_citations"]),1)
        self.assertEqual(v["H_proposed"][p["candidate"]]["verdicts"]["M"],"unknown")
        self.assertFalse(v["decision_authority"])

    def test_changed_same_request_quarantines_old_claim(self):
        e,raw=source(1,"timeout = 100")
        t=TentativeState()
        t.update([proposal(1,raw,e)])
        later,_=source(2,"timeout = 200")
        self.assertEqual(t.project([e])["active_proposals"],1)
        v=t.project([e,later])
        self.assertEqual(v["active_proposals"],0)
        self.assertEqual(len(v["quarantined"]),1)
        self.assertEqual(v["H_proposed"],{})
        self.assertEqual(v["F_citations"],[])

    def test_other_request_does_not_invalidate(self):
        e,raw=source(1,"timeout = 100")
        later,_=source(2,"timeout = 200",{"target":"other"})
        t=TentativeState()
        t.update([proposal(1,raw,e)])
        self.assertEqual(t.project([e,later])["active_proposals"],1)

    def test_repeated_content_has_one_literal_span(self):
        e,raw=source(1,"timeout = 100")
        f,_=source(-2,raw)
        t=TentativeState()
        t.update([proposal(1,raw,e),proposal(-2,raw,f)])
        v=t.project([e,f])
        self.assertEqual(len(v["F_citations"]),1)
        self.assertEqual(set(v["F_citations"][0]["refs"]),{1,-2})


if __name__=="__main__":
    unittest.main()


class ProtocolPromptTests(unittest.TestCase):
    def test_explicit_empty_and_enum_example(self):
        p=extraction_prompt({2:None,-1:None})
        self.assertIn("Evidence-Proposals: []",p)
        self.assertIn("Optionally",p)
        self.assertIn("Never put it after Action Input",p)
        self.assertIn('"condition":"M"',p)
        self.assertIn("condition must be ONE letter",p)
        self.assertIn("Put reasoning in interpretation",p)
        self.assertIn("[-1,2]",p)
        self.assertIn("replace ALL example values",p)
        self.assertIn("do not add a tool or retry",p)


class ExtractionDueTests(unittest.TestCase):
    def test_material_event_gate(self):
        from types import SimpleNamespace
        from semantic_fact_state import extraction_due
        a=dict(ref=2,effect={"outcome":"no_tracked_diagnostic_effect"},delta={})
        ledger=SimpleNamespace(actions=[a],state={})
        self.assertFalse(extraction_due(ledger,{},[]))
        self.assertTrue(extraction_due(ledger,{1:None},[]))
        self.assertFalse(extraction_due(ledger,{1:None,2:None},[1]))
        a["effect"]["outcome"]="receipt_bound_object_verdict"
        self.assertTrue(extraction_due(ledger,{1:None,2:None},[1]))
        self.assertFalse(extraction_due(ledger,{1:None,2:None},[1,2]))
        a["effect"]["outcome"]="repeat"
        self.assertFalse(extraction_due(ledger,{1:None,2:None},[1]))

    def test_completed_source_batch(self):
        from types import SimpleNamespace
        from semantic_fact_state import extraction_due
        a=dict(ref=2,effect={"outcome":"comparison_input_change"},delta={"source_delta":["app"]})
        ledger=SimpleNamespace(actions=[a],state={"sources":{"app":{"status":"partial"}}})
        self.assertFalse(extraction_due(ledger,{1:None,2:None},[1]))
        ledger.state["sources"]["app"]["status"]="all_listed_sources_observed"
        self.assertTrue(extraction_due(ledger,{1:None,2:None},[1]))
