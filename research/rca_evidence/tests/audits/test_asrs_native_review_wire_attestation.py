import unittest
from asrs_native_review_wire_attestation import freeze_native_review,verify_frozen_wire


class NativeReviewWireTest(unittest.TestCase):
    def settings_fixture(self):
        return dict(model="qwen3.8-flash",temperature=0.0,qwen=False,settings={"review_tokens":16384})

    def actual_kwargs_fixture(self):
        return dict(model="qwen3.8-flash",temperature=0.0,max_completion_tokens=16384,
                    messages=[{"role":"user","content":"synthetic comparison prompt"}],
                    response_format={"type":"json_object"})

    def test_exact_alias_only(self):
        original=self.actual_kwargs_fixture()
        wire,proof=freeze_native_review(original,self.settings_fixture())
        self.assertTrue(verify_frozen_wire(wire,self.settings_fixture(),proof))
        self.assertEqual(dict(wire),
                         {("max_tokens" if k=="max_completion_tokens" else k):v for k,v in original.items()})
        self.assertTrue(proof["provider_default_thinking"])
        self.assertFalse(proof["authorizes_dispatch"])

    def test_identical_prompt_does_not_admit_manually_changed_temperature(self):
        x=self.actual_kwargs_fixture()
        with self.assertRaises(ValueError):
            freeze_native_review(dict(x,temperature=0.6),self.settings_fixture())
        wire,proof=freeze_native_review(x,self.settings_fixture())
        with self.assertRaises(ValueError):
            verify_frozen_wire(dict(wire,temperature=0.6),self.settings_fixture(),proof)

    def test_legacy_thinking_or_extra_body_never_passes(self):
        x=self.actual_kwargs_fixture()
        for extras in ({'enable_thinking':False},{'extra_body':{}},{'extra_body':{'enable_thinking':False}},
                       {'max_tokens':16384}, {'stream':False}):
            with self.subTest(extras=extras),self.assertRaises(ValueError):
                freeze_native_review(dict(x,**extras),self.settings_fixture())
        wire,proof=freeze_native_review(x,self.settings_fixture())
        with self.assertRaises(ValueError):
            verify_frozen_wire(dict(wire,enable_thinking=False),self.settings_fixture(),proof)
        with self.assertRaises(ValueError):
            freeze_native_review(x,dict(self.settings_fixture(),qwen=True))

    def test_mutated_prompt_limit_and_authority_refused(self):
        x=self.actual_kwargs_fixture()
        wire,proof=freeze_native_review(x,self.settings_fixture())
        for mutant in (dict(wire,max_tokens=4096),dict(wire,messages=[dict(role="user",content="other")] ),
                       dict(wire,response_format={"type":"text"})):
            with self.assertRaises(ValueError):
                verify_frozen_wire(mutant,self.settings_fixture(),proof)
        with self.assertRaises(ValueError):
            verify_frozen_wire(wire,self.settings_fixture(),dict(proof,authorizes_dispatch=True))

if __name__=="__main__":
    unittest.main()
