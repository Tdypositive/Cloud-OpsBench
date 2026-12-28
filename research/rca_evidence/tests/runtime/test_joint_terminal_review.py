"""Joint protocol checks both independent answers without accessing labels."""
import unittest
from copy import deepcopy
from performance_semantic_review import digest
from focused_numbered_review import expand_observations
from joint_terminal_review import prepare,prompt,validate,SCHEMA
import test_asrs_adaptive_review as fixtures


class JointTerminalReviewTest(unittest.TestCase):
    def setUp(self):
        f=fixtures.AdaptiveReviewTest()
        f.setUp()
        self.incident=f.mixed
        self.answer=f.mixed_response
        cause,_,target=self.incident["candidate"].partition("@")
        self.context={"question":"Reported incident: "+self.incident["symptom"],"lead":"C1",
            "candidates":[{"id":"C1","root_cause":cause,"fault_object":target},
                          {"id":"C2","root_cause":"alternative","fault_object":"app/other"}],
            "observations":[{"step":1,"status":"observed","spans":[{"id":"E1.0","text":"positive witness"}]},
                            {"step":2,"status":"observed","spans":[{"id":"E2.0","text":"positive witness"},
                                                                  {"id":"E2.1","text":"possible contradiction"}]},
                            {"step":3,"status":"error","spans":[]}],"tools":"not included"}
        self.packet=prepare(self.incident,self.context)
        self.response={"packet_id":self.packet["packet_id"],"incident":self.answer,
                       "final":{"verdict":"supported","candidate_id":"C1","evidence_ids":["E1.0"]}}

    def test_lossless_full_context_and_both_checks(self):
        p=self.packet
        self.assertEqual(p["schema"],SCHEMA)
        self.assertEqual(p["incident"],self.incident)
        self.assertEqual(expand_observations(p["final_context"]),self.context["observations"])
        self.assertEqual(p["final_context"]["candidates"],self.context["candidates"])
        self.assertEqual(p["final_context"]["observations"][1]["spans"][0],{"id":"E2.0","same_text_as":"E1.0"})
        result=validate(p,self.response)
        self.assertTrue(result["both_checks_positive"])
        self.assertFalse(result["native_acceptance_authorized"])
        self.assertIn("possible contradiction",prompt(p))
        self.assertIn("may disagree",prompt(p))
        self.assertNotIn("not included",prompt(p))

    def test_one_positive_does_not_erase_other_negative(self):
        p,r=self.packet,self.response
        for verdict,candidate in (("supported","C2"),("conflict","C1"),("unknown","C1")):
            response=r|{"final":{"verdict":verdict,"candidate_id":candidate,"evidence_ids":["E2.1"]}}
            self.assertFalse(validate(p,response)["both_checks_positive"])
        undetermined=self.answer|{"verdict":"undetermined","witness_ids":[],"alternative_checks":[]}
        self.assertFalse(validate(p,r|{"incident":undetermined})["both_checks_positive"])

    def test_missing_or_forged_identity_never_qualifies(self):
        p,r=self.packet,self.response
        for final in (None,{"verdict":"supported","candidate_id":"C1","evidence_ids":["fake"]},
                      {"verdict":"supported","candidate_id":"C9","evidence_ids":["E1.0"]},
                      {"verdict":"supported","candidate_id":"C1","evidence_ids":[]},
                      {"verdict":"supported","candidate_id":"C1","evidence_ids":["E1.0","E1.0"]}):
            self.assertIsNone(validate(p,r|{"final":final}))
        self.assertIsNone(validate(p,r|{"packet_id":"stale"}))
        self.assertIsNone(validate(p,r|{"incident":self.answer|{"packet_id":"stale"}}))
        self.assertIsNone(validate(p,{"packet_id":p["packet_id"],"incident":self.answer}))
        changed=deepcopy(p)
        changed["final_context"]["observations"][1]["spans"][1]["text"]="changed"
        self.assertIsNone(validate(changed,r))
        self.assertIsNone(prepare(self.incident,self.context|{"question":"different incident"}))
        self.assertIsNone(prepare(self.incident,self.context|{"lead":"C2"}))

    def test_exact_normalization_does_not_skip_either_check(self):
        r=deepcopy(self.response)
        for check in r["incident"]["alternative_checks"]:
            check["span_id"]=str(check["span_id"])
        checked=validate(self.packet,r)
        self.assertTrue(checked["both_checks_positive"])
        self.assertTrue(checked["incident"]["adaptive_normalization_edits"])
        r["final"]["verdict"]="conflict"
        self.assertFalse(validate(self.packet,r)["both_checks_positive"])

    def test_oversized_context_falls_back_without_truncation(self):
        c=deepcopy(self.context)
        c["observations"][1]["spans"][1]["text"]="x"*180001
        self.assertIsNone(prepare(self.incident,c))
        self.assertEqual(len(c["observations"][1]["spans"][1]["text"]),180001)


    def test_original_parser_tuple_contract(self):
        from types import SimpleNamespace
        from joint_terminal_review import parse_final
        checked=validate(self.packet,self.response)
        parsed={"verdict":"supported","candidate_id":"C1","evidence":[{"step":1}]}
        seen=[]
        def parse(text):
            import json
            seen.append(json.loads(text))
            return parsed,None
        numbered=SimpleNamespace(lead="C1",parse=parse)
        self.assertEqual(parse_final(numbered,checked),parsed)
        self.assertEqual(seen,[self.response["final"]])
        for returned in ((None,"invalid_evidence_ids"),(parsed,"invalid_json"),
                         (dict(parsed,candidate_id="C2"),None),(dict(parsed,evidence=[]),None)):
            numbered.parse=lambda text:returned
            self.assertIsNone(parse_final(numbered,checked))
        numbered.parse=lambda text:(_ for _ in ()).throw(AssertionError("must not parse negative"))
        self.assertIsNone(parse_final(numbered,dict(checked,both_checks_positive=False)))
