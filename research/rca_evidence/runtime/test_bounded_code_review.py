"""Offline bounded comparison prompt identity and unchanged response semantics."""
import json
import unittest
from copy import deepcopy
from performance_semantic_review import digest
from code_semantic_review import validate_response
from bounded_code_review import review_prompt,compare
import test_evidence_progress as fixtures


class BoundedCodeReviewTests(unittest.TestCase):
    def setUp(self):
        f=fixtures.MultiMechanism()
        f.setUp()
        # Synthetic comparison packet exercising the same source catalogue.
        # No claim that source-only receipts establish runtime effect.
        p=deepcopy(f.fx.packet)
        p["schema"]="code_comparison_v2"
        p["packet_id"]=digest({k:v for k,v in p.items() if k!="packet_id"})
        self.packet=p
        self.response=dict(packet_id=p["packet_id"],files=f.rows,verdict="undetermined",
            selected_cause=None,effect_id=None,effect_quote=None,rationale="Comparison unresolved.")

    def test_complete_immutable_packet_and_unchanged_validator(self):
        original=deepcopy(self.packet)
        p=review_prompt(self.packet)
        self.assertEqual(json.loads(p.rsplit("\n",1)[-1]),original)
        self.assertEqual(self.packet,original)
        self.assertTrue(compare(original)["evidence_packet_equal"])
        self.assertIn("diagnostic candidate is deliberately absent",p)
        self.assertIn("return undetermined",p)
        self.assertIsNotNone(validate_response(original,self.response))
        self.assertIsNone(validate_response(original,self.response|{"files":self.response["files"][:-1]}))
        self.assertIsNone(validate_response(original,self.response|{"verdict":"code_more_supported"}))

    def test_stale_or_different_schema_not_rewritten(self):
        for p in (None, self.packet|{"packet_id":"stale"},
                  self.packet|{"schema":"code_source_hypothesis_v1"}):
            with self.assertRaises(ValueError):
                review_prompt(p)
