from unittest import TestCase

from code_semantic_review import CAUSES
from performance_semantic_review import digest
from review_reuse_probe import retain_reuse


class TestReuse(TestCase):
    def setUp(self):
        causes = sorted(CAUSES)
        self.effect = dict(id=0,ref=-1,effect_eligible=True,compatible_code_causes=causes[:1])
        self.packet = dict(schema="code_comparison_v2",candidate_causes=causes,effects=[self.effect])
        self.review = dict(status="structurally_valid_code_assessment",
                           comparative_verdict="code_more_supported",selected_cause=causes[0],
                           effect_id=0,effect_ref=-1)
        self.bind()

    def bind(self):
        self.packet.pop("packet_id",None)
        self.review["packet_id"] = self.packet["packet_id"] = digest(self.packet)

    def test_cannot_grant(self):
        self.assertFalse(retain_reuse(False,self.packet,self.review))
        self.assertTrue(retain_reuse(True,self.packet,self.review))

    def test_generic_or_untyped(self):
        self.effect["compatible_code_causes"]=sorted(CAUSES)
        self.bind()
        self.assertFalse(retain_reuse(True,self.packet,self.review))
        del self.effect["compatible_code_causes"]
        self.bind()
        self.assertFalse(retain_reuse(True,self.packet,self.review))

    def test_wrong_selected_cause(self):
        self.review["selected_cause"]=sorted(CAUSES)[-1]
        self.assertFalse(retain_reuse(True,self.packet,self.review))

    def test_rebind(self):
        self.review["effect_ref"]=2
        self.assertFalse(retain_reuse(True,self.packet,self.review))
        self.review["effect_ref"]=-1
        self.effect["text"]="new"
        self.assertFalse(retain_reuse(True,self.packet,self.review))

    def test_noncode_unchanged(self):
        for base in (True,False):
            self.assertEqual(retain_reuse(base,None,dict(status="structurally_valid_semantic_assessment")),base)

    def test_ineligible(self):
        self.effect["effect_eligible"]=False
        self.bind()
        self.assertFalse(retain_reuse(True,self.packet,self.review))

    def test_limited_vocabulary(self):
        self.packet["candidate_causes"]=sorted(CAUSES)[:2]
        self.bind()
        self.assertFalse(retain_reuse(True,self.packet,self.review))
