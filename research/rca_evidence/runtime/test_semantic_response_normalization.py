import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from copy import deepcopy

from model_runtime import BudgetModel
from semantic_shadow import semantic_shadow, assess_shadow
from semantic_response_normalization import normalize_response
from performance_semantic_review import prepare_packet
import test_performance_semantic_review


class RuntimeNormalizationTest(unittest.TestCase):
    def test_live_shadow_normalization_preserves_original_journal_and_gate(self):
        fixture=test_performance_semantic_review.SemanticReviewTest()
        ledger,candidate,info=fixture.fixture()
        packet=prepare_packet(ledger,candidate,info)["packet"]
        answer=fixture.answer(packet)
        answer["verdict"]="code_mechanism_indicated"
        answer["rationale"]="r"*400
        answer["files"][0].update(status="code_mechanism_indicated",line_start=1,line_end=1,
                                  quote="func spin() { for {} }")
        original=deepcopy(answer)
        calls=[]
        def completion(**kwargs):
            calls.append(kwargs)
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                content=json.dumps(answer)),finish_reason="stop")],usage=None,
                model="fixture",id="normalization")
        sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
        state=SimpleNamespace(max_steps=1,finished=False,stop_reason=None)
        with TemporaryDirectory() as tmp, semantic_shadow():
            model=BudgetModel(sdk,state,Path(tmp)/"model.jsonl")
            result=assess_shadow(state,ledger,candidate,info,remaining_models=1,review_tokens=2048)
            self.assertEqual(result["comparative_verdict"],"code_mechanism_indicated")
            self.assertEqual(result["relocated_source_locations"],
                             [{"ref":packet["sources"][0]["ref"],"line_start":2,"line_end":2}])
            self.assertEqual(result["normalization_edits"],["exact_unique_quote_relocated","rationale_presentation_length"])
            self.assertFalse(result["native_acceptance_authorized"])
            self.assertEqual(candidate.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
            self.assertEqual(json.loads(model.records[0]["text"]),original)
            self.assertEqual(answer,original)
            cached=assess_shadow(state,ledger,candidate,info,remaining_models=0,review_tokens=2048)
            self.assertTrue(cached["reused"])
            self.assertEqual(cached["relocated_source_locations"],result["relocated_source_locations"])
            self.assertEqual(len(calls),1)
            self.assertFalse(state.finished)

    def test_does_not_relax_scope_or_change_verdict(self):
        fixture=test_performance_semantic_review.SemanticReviewTest()
        packet=fixture.packet()
        answer=fixture.answer(packet)
        answer["rationale"]="r"*400
        self.assertIsNotNone(normalize_response(packet,answer))
        self.assertIsNone(normalize_response(packet,dict(answer,files=answer["files"][:1])))
        self.assertIsNone(normalize_response(packet,dict(answer,packet_id="foreign")))
        answer["files"][0].update(status="code_mechanism_indicated",line_start=1,line_end=1,
                                  quote="func spin() { for {} }")
        self.assertIsNone(normalize_response(packet,answer))
        answer["verdict"]="code_mechanism_indicated"
        answer["files"][0]["quote"]="nonexistent evidence"
        self.assertIsNone(normalize_response(packet,answer))


if __name__=="__main__":
    unittest.main()
