from copy import deepcopy
import unittest
from focused_numbered_review import SCHEMA
from asrs_numbered_lossless_overlap import trial,unpack


class OverlapTest(unittest.TestCase):
    def setUp(self):
        self.small="显示源码 contains a verified local phrase, not a causal result. "*3
        self.large="prefix "+self.small+" suffix"
        self.body=dict(schema=SCHEMA,lead="C1",candidates=[dict(id="C1"),dict(id="C2")],
                         observations=[dict(step=1,tool="GetSourceCode",status="observed",
                            spans=[dict(id="A",text=self.large),dict(id="B",text=self.small)]),
                                       dict(step=2,tool="GetAlerts",status="observed",
                            spans=[dict(id="C",same_text_as="B")])])

    def test_partial_overlap_roundtrips_unicode_and_existing_alias(self):
        out,x=trial(self.body)
        self.assertGreater(x["byte_delta"],0)
        self.assertEqual(x["slice_aliases"],1)
        self.assertFalse(x["provider_prompt_modified"])
        self.assertEqual(unpack(out)["observations"][1]["spans"][0]["text"],self.small)
        self.assertEqual(out["candidates"],self.body["candidates"])

    def test_cross_receipt_slice_rejected(self):
        x=deepcopy(self.body)
        x["observations"][1]["spans"][0]=dict(id="C",same_text_slice=["A",0,5])
        with self.assertRaises(ValueError):
            unpack(x)

    def test_invalid_slice_or_duplicate_id_is_invalid(self):
        x=deepcopy(self.body)
        x["observations"][0]["spans"][1]=dict(id="B",same_text_slice=["A",0,999999])
        with self.assertRaises(ValueError):
            unpack(x)
        x["observations"][0]["spans"][1]=dict(id="A",text="duplicate")
        with self.assertRaises(ValueError):
            unpack(x)

    def test_unprofitable_alias_does_not_add_prompt_bytes(self):
        x=deepcopy(self.body)
        x["observations"][0]["spans"][1]=dict(id="B",text="prefix")
        y,r=trial(x)
        self.assertEqual(r["byte_delta"],0)
        self.assertEqual(y,x)

if __name__=="__main__":
    unittest.main()
