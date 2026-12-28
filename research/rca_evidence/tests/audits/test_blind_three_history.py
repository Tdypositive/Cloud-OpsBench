import unittest
from unittest.mock import patch

from blind_three_history import compare, verify_plan
from blind_node_review import dump
from test_blind_three_arm import row


class Historical(unittest.TestCase):
    def test_plan_drift(self):
        plan = dict(count=3, order="o")
        with patch("pathlib.Path.read_bytes", return_value=dump(dict(plan=plan)).encode()):
            verify_plan(plan)
            with self.assertRaises(ValueError):
                verify_plan(dict(plan, order="other"))

    def test_overlap_is_not_a_new_trial(self):
        index, answers, streams = {}, [{}, {}], [[], []]
        for i in range(28):
            r = row(i % 12)
            key = str(i)
            if 12 <= i < 24:
                r["kind"] = "masked"
            if i >= 24:
                r["body"]["observations"][-1]["spans"] = r["body"]["observations"][-1]["spans"][:1]
            index[key] = r
            for stage in range(2 if i < 24 else 1):
                pick = r["body"]["candidates"][stage]
                ref = r["body"]["observations"][0]["spans"][0]["id"]
                answers[stage][key] = ("selected", pick, False)
                streams[stage].append(dict(prompt_sha256=key, text=dump(dict(choice=pick["id"], evidence_ids=[ref]))))
        judge = lambda c, p: p["id"] == "a"
        stats = compare(index, answers, streams, judge)
        self.assertEqual(stats["59_empty"]["right_kept"], 4)
        self.assertEqual(stats["repeat_ordered"]["right_kept_to_right_lost"], 12)
        streams[1][0]["text"] = streams[0][0]["text"]
        with self.assertRaises(ValueError):
            compare(index, answers, streams, judge)
