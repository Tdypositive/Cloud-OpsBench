import json
import unittest
from copy import deepcopy

from performance_semantic_review import digest
from semantic_response_replay import replay
import test_performance_semantic_review


class SemanticReplayTest(unittest.TestCase):
    def setUp(self):
        self.fixture=test_performance_semantic_review.SemanticReviewTest()
        self.packet=self.fixture.packet()

    def run_response(self,answer,packet=None):
        return replay(packet or self.packet,{"status":"received","finish_reason":"stop","text":json.dumps(answer)})

    def test_unique_exact_location_and_length_only(self):
        p=self.packet
        a=self.fixture.answer(p)
        a["verdict"]="code_mechanism_indicated"
        a["files"][0].update(status="code_mechanism_indicated",line_start=1,line_end=1,
                            quote="func spin() { for {} }",reason="x"*180)
        a["rationale"]="r"*400
        original=deepcopy(a)
        checked,edits=self.run_response(a)
        self.assertEqual(a,original)
        self.assertEqual(checked["comparative_verdict"],a["verdict"])
        self.assertEqual(edits,["exact_unique_quote_relocated","file_reason_presentation_length","rationale_presentation_length"])
        self.assertFalse(checked["native_acceptance_authorized"])

    def test_does_not_invent_coverage_or_resolve_semantic_conflicts(self):
        a=self.fixture.answer(self.packet)
        a["rationale"]="r"*400
        self.assertIsNotNone(self.run_response(a)[0])
        self.assertIsNone(self.run_response(dict(a,files=a["files"][:1]))[0])
        self.assertIsNone(self.run_response(dict(a,packet_id="wrong"))[0])
        a["files"][0].update(status="code_mechanism_indicated",line_start=1,line_end=1,quote="func spin() { for {} }")
        self.assertIsNone(self.run_response(a)[0])
        a["verdict"]="code_mechanism_indicated"
        a["files"][0]["quote"]="invented"
        self.assertIsNone(self.run_response(a)[0])

    def test_no_whitespace_or_ambiguous_relocation(self):
        a=self.fixture.answer(self.packet)
        a["verdict"]="code_mechanism_indicated"
        a["files"][0].update(status="code_mechanism_indicated",line_start=1,line_end=1,quote=" func spin() { for {} }")
        self.assertIsNone(self.run_response(a)[0])
        p=deepcopy(self.packet)
        p["sources"][0]["text"]+="func spin() { for {} }\n"
        p.pop("packet_id")
        p["packet_id"]=digest(p)
        a["packet_id"]=p["packet_id"]
        a["files"][0]["quote"]="func spin() { for {} }"
        self.assertIsNone(self.run_response(a,p)[0])


if __name__=="__main__":
    unittest.main()
