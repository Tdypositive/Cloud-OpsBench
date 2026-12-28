import unittest,json
from copy import deepcopy
from types import SimpleNamespace
from focused_numbered_review import compact_context,expand_observations,focused_prompt,FocusedPacket,SCHEMA


class FocusedNumberedReviewTests(unittest.TestCase):
    def context(self):
        return {"question":"Example incident","lead":"C1",
            "candidates":[{"id":"C1","root_cause":"hypothesis","fault_object":"app/demo"},
                          {"id":"C2","root_cause":"rival","fault_object":"app/other"}],
            "tools":"An unrelated tool catalogue",
            "observations":[{"step":1,"tool":"GetAppYAML","arguments":{"app_name":"demo"},
                "status":"observed","spans":[{"id":"E1.0","text":"same observation"},
                                             {"id":"E1.17","text":"distinct contradiction"}]},
                {"step":2,"tool":"GetAppYAML","arguments":{"app_name":"other"},
                 "status":"observed","spans":[{"id":"E2.0","text":"same observation"}]},
                {"step":3,"tool":"GetErrorLogs","arguments":{},"status":"error","spans":[]}]}

    def test_lossless_text_projection_preserves_scope_and_rivals(self):
        original=self.context()
        body=compact_context(original)
        self.assertEqual(body["schema"],SCHEMA)
        self.assertNotIn("tools",body)
        self.assertEqual(body["observations"][1]["spans"],[{"id":"E2.0","same_text_as":"E1.0"}])
        self.assertEqual(expand_observations(body),original["observations"])
        self.assertEqual(body["candidates"],original["candidates"])
        self.assertEqual(original,self.context())
        prompt=focused_prompt(original)
        self.assertIn("distinct contradiction",prompt)
        self.assertIn("Select another listed candidate",prompt)
        self.assertIn("Do not assume the prior assessment is correct",prompt)
        self.assertNotIn(original["tools"],prompt)

    def test_wrapper_delegates_original_parser_without_changing_verdict(self):
        c=self.context()
        packet=SimpleNamespace(lead=c["lead"],candidates={r["id"]:r for r in c["candidates"]},
            observations=c["observations"],parse=lambda *a:("original parser",a))
        wrapper=FocusedPacket(packet)
        self.assertEqual(wrapper.prompt(c["question"],c["tools"]),focused_prompt(c))
        self.assertEqual(wrapper.parse("rejected",None),("original parser",("rejected",None)))
        with self.assertRaises(ValueError):
            wrapper.prompt(c["question"],c["tools"],repair={})

    def test_invalid_reference_or_repeated_id_cannot_expand(self):
        body=compact_context(self.context())
        invalid=deepcopy(body)
        invalid["observations"][1]["spans"][0]["same_text_as"]="invented"
        with self.assertRaises(KeyError):
            expand_observations(invalid)
        invalid=deepcopy(body)
        invalid["observations"][1]["spans"][0]["id"]="E1.0"
        with self.assertRaises(ValueError):
            expand_observations(invalid)
