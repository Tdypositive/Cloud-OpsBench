"""Pure protocol and actual parser regression tests (no provider)."""
import json
import unittest
from shared_output_protocol import REMINDER,AUTO_MARKER,add_reminder,verify_delivery

class SharedProtocolTests(unittest.TestCase):
    def test_disabled_identical(self):
        for p in ("original", "original"+AUTO_MARKER+'[{"ref":-1}]'):
            self.assertEqual(add_reminder(p),p)
    def test_enabled_native(self):
        self.assertEqual(add_reminder("original",True),"original"+REMINDER)
    def test_enabled_receipts_exact(self):
        tail='[{"ref":-1,"observation":"raw\\ntext"}]'
        p="original"+AUTO_MARKER+tail
        result=add_reminder(p,True)
        self.assertEqual(result,"original"+REMINDER+AUTO_MARKER+tail)
        self.assertEqual(json.loads(result.rsplit(AUTO_MARKER,1)[1]),json.loads(tail))
    def test_invalid_flag(self):
        with self.assertRaises(ValueError):
            add_reminder("original",1)
    def test_missing_or_duplicate_delivery_rejected(self):
        p=add_reminder("original",True)
        for actual in ("original",p+REMINDER):
            with self.assertRaises(ValueError):
                verify_delivery({"steps":[{"prompt":actual}]},[{"round":1,"prompt":actual}],[],True)
        with self.assertRaises(ValueError):
            verify_delivery({"steps":[{"prompt":p}]},[{"round":1,"prompt":"other"}],[],True)
    def test_diagnostic_only_delivery(self):
        p=add_reminder("original",True)
        trace={"steps":[{"prompt":p}]}
        journal=[{"round":1,"prompt":p},{"round":2,"prompt":"numbered"},
                 {"round":3,"prompt":"semantic","request_kind":"performance_semantic_shadow"}]
        verify_delivery(trace,journal,[{"review_attempts":[{"model_call":2}]}],True)
        with self.assertRaises(ValueError):
            verify_delivery(trace,journal,[],True)
    def test_parser_still_requires_literal_thought(self):
        from native_baseline import ROOT,native_module
        parser=native_module(ROOT).OutputParser()
        good=parser.parse("Thought: inspect current evidence\nAction: GetAlerts\nAction Input: {}")
        bad=parser.parse("Analysis: inspect current evidence\nAction: GetAlerts\nAction Input: {}")
        self.assertEqual(good["thought"],"inspect current evidence")
        self.assertIsNone(bad["thought"])
        self.assertEqual(good["action_name"],bad["action_name"])
        self.assertEqual(good["action_input"],bad["action_input"])
