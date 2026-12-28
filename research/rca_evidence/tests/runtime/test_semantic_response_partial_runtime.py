"""Verify scoped partial shadow outputs never change the stopping gate."""
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from model_runtime import BudgetModel
from performance_semantic_review import prepare_packet
from semantic_shadow import semantic_shadow, assess_shadow
import test_performance_semantic_review


class PartialRuntimeTest(unittest.TestCase):
    def test_incomplete_assessment_preserves_local_observations_without_native_credit(self):
        for stale in (False,True):
            with self.subTest(stale=stale), TemporaryDirectory() as tmp, semantic_shadow():
                fixture=test_performance_semantic_review.SemanticReviewTest()
                ledger,candidate,info=fixture.fixture()
                prepared=prepare_packet(ledger,candidate,info)
                packet=prepared["packet"]
                answer=fixture.answer(packet)
                answer["files"]=answer["files"][:1]
                answer["files"][0].update(status="code_mechanism_indicated",line_start=1,line_end=1,
                                          quote="func spin() { for {} }")
                calls=[]
                def completion(**kwargs):
                    calls.append(kwargs)
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
                        content=json.dumps(answer)),finish_reason="stop")],usage=None,
                        model="fixture",id="partial-shadow")
                sdk=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=completion)))
                state=SimpleNamespace(max_steps=1,finished=False,stop_reason=None)
                model=BudgetModel(sdk,state,Path(tmp)/"model.jsonl")
                args=dict(remaining_models=1,review_tokens=2048)
                if stale:
                    with patch("semantic_shadow.prepare_packet",side_effect=[prepared,{"packet":None}]):
                        result=assess_shadow(state,ledger,candidate,info,**args)
                    self.assertEqual(result["status"],"semantic_review_evidence_changed")
                    self.assertNotIn("local_source_evidence",result)
                    self.assertNotIn("code_indication_refs",result)
                else:
                    result=assess_shadow(state,ledger,candidate,info,**args)
                    self.assertEqual(result["status"],"semantic_review_invalid_response")
                    partial=result["local_source_evidence"]
                    self.assertEqual(partial["unreviewed_source_refs"],[packet["sources"][1]["ref"]])
                    self.assertEqual(partial["code_indications"],[{"ref":packet["sources"][0]["ref"],
                                                                    "line_start":2,"line_end":2}])
                    self.assertEqual(partial["review_gap"],"missing_or_invalid_file_assessment")
                    self.assertFalse(partial["source_read_gap"])
                    self.assertTrue(partial["resource_claim_conflicts_with_local_indication"])
                self.assertNotIn("comparative_verdict",result)
                self.assertFalse(result["native_acceptance_authorized"])
                self.assertEqual(candidate.conditions,dict(B="supported",M="unknown",L="unknown",X="unknown"))
                self.assertEqual(json.loads(model.records[0]["text"]),answer)
                cached=assess_shadow(state,ledger,candidate,info,remaining_models=0,review_tokens=2048)
                self.assertTrue(cached["reused"])
                self.assertEqual(cached["status"],result["status"])
                self.assertEqual(cached.get("local_source_evidence"),result.get("local_source_evidence"))
                self.assertEqual(len(calls),1)
                self.assertFalse(state.finished)


if __name__=="__main__":
    unittest.main()
