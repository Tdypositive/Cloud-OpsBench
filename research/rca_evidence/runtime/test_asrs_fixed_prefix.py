import unittest
from copy import deepcopy
from asrs_fixed_prefix import compare_prefix
from asrs_bounded import graded_decide
import test_asrs_bounded


class FixedPrefixTest(unittest.TestCase):
    def event(self, **kwargs):
        f=test_asrs_bounded.BoundedTest()
        evaluated=f.rows(f.fixture(**kwargs),test_asrs_bounded.PROTOCOL)
        gate=graded_decide(evaluated,proposed=evaluated[0][0].identity,
                           format_valid=True,remaining_tools=0,remaining_models=0)
        return {"asrs_conditions":[info for _,info in evaluated],"asrs_decision":gate}

    def test_same_prefix_separates_qualification_from_review_and_accuracy(self):
        event=self.event(proto="UDP")
        original=deepcopy(event)
        result=compare_prefix(event)
        self.assertEqual(event,original)
        self.assertFalse(result["strict_qualified"])
        self.assertTrue(result["bml_qualified"])
        self.assertTrue(result["bounded_qualified"])
        self.assertEqual(result["unified_next_action"],"review")
        self.assertEqual(result["global_x"],"unknown")

    def test_inconsistent_prefix_cannot_be_compared(self):
        event=self.event(proto="UDP")
        event["asrs_conditions"][0]["conditions"]["B"]["positive"]=[]
        with self.assertRaises(ValueError):
            compare_prefix(event)
        event=self.event(proto="UDP")
        event["asrs_decision"]["conditions"]={}
        with self.assertRaises(ValueError):
            compare_prefix(event)


if __name__=="__main__":
    unittest.main()
