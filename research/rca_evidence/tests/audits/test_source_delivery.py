import unittest
from source_delivery_audit import AUTO_MARKER, measure, json, sha256


class Delivery(unittest.TestCase):
    def setUp(self):
        self.r=dict(ref=-1,arguments=dict(app_name="demo",file_path="x.go"),
                    tool="GetSourceCode",observation='a\n"b"')
        self.receipt=dict(self.r,step=-1,observation_sha256=sha256(self.r["observation"].encode()).hexdigest())

    def test_distinct_calls(self):
        prompt=AUTO_MARKER+json.dumps([self.r],ensure_ascii=False)
        result=measure([prompt,"unrelated",prompt],[self.receipt])
        self.assertEqual(result["repeat_deliveries"],1)
        self.assertEqual(result["repeat_chars"],8)
        self.assertEqual(result["serialized_source_chars"],16)

    def test_missing(self):
        self.assertEqual(measure(["empty"],[self.receipt])["not_displayed"],1)

    def test_mismatch(self):
        for row in (dict(self.r,ref=-2),dict(self.r,observation="bad"),dict(self.r,arguments={})):
            with self.assertRaises(AssertionError):
                measure([AUTO_MARKER+json.dumps([row])],[self.receipt])

    def test_duplicate(self):
        with self.assertRaises(AssertionError):
            measure([AUTO_MARKER+json.dumps([self.r,self.r])],[self.receipt])
