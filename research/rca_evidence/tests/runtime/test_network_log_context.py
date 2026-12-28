"""Structured log signals are context only, with no object or cause attribution."""
import json
import unittest
from performance_context_sources import log_context


class NetworkLogTest(unittest.TestCase):
    def envelope(self, **fields):
        record = dict(severity="warning",message="operation failed",
                      error="rpc error: code = DeadlineExceeded")
        record.update(fields)
        return dict(total_log_count=9,total_errors=1,patterns=[dict(
            count=1,sample="2026-01-01T03:00:00Z "+json.dumps(record))])

    def read(self, value):
        return log_context(value,summary=True)

    def test_equivalent_envelopes(self):
        obj = self.envelope()
        for _ in range(3):
            self.assertEqual(self.read(obj)["signals"],["rpc_deadline"])
            obj = json.dumps(obj)
        self.assertEqual(self.read(obj)["status"],"unverified")

    def test_no_field_join_or_incidental_payload(self):
        for row in (dict(message="grpc",error="context canceled"),
                    dict(error=None,payload="rpc error: context canceled"),
                    dict(severity="info"),dict(error=["grpc deadline exceeded"])):
            self.assertEqual(self.read(self.envelope(**row))["signals"],[])

    def test_separate_outcomes(self):
        for msg, signal in (("rpc error: upstream request timeout","rpc_upstream_timeout"),
                            ("grpc context canceled","rpc_cancelled")):
            self.assertEqual(self.read(self.envelope(error=msg))["signals"],[signal])

    def test_bad_counts_or_duplicate_keys(self):
        obj = self.envelope()
        raw = json.dumps(obj).replace('{"total_log_count"', '{"total_log_count":1,"total_log_count"')
        for value in (raw,json.dumps(raw),json.dumps(json.dumps(dict(obj,total_errors=2))),
                      json.dumps("{} trailing"),"No error logs found"):
            self.assertEqual(self.read(value)["status"],"unverified")

    def test_no_status_promotion_without_warning(self):
        self.assertFalse(self.read(self.envelope(severity="debug"))["signals"])
        self.assertFalse(self.read(self.envelope(error="timeout"))["signals"])

    def test_legacy_mapping_and_conflicting_levels(self):
        self.assertEqual(self.read(str(self.envelope()))["signals"],["rpc_deadline"])
        self.assertFalse(self.read(self.envelope(level="info"))["signals"])
        ambiguous = str(self.envelope()).replace("{'total_log_count'", "{'total_log_count':0,'total_log_count'")
        self.assertEqual(self.read(ambiguous)["status"],"unverified")
