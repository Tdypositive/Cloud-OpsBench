"""Phase 69 boundary checks with constructed data. No remote calls."""
import unittest

from blind_three_latency import (MODEL, concordance, digest, metrics, paired, panel,
                                 summary)
from branch_ledger import Denied
from test_blind_three_main import mock_panel


def sample():
    usage = dict(prompt_tokens=10, completion_tokens=18000, total_tokens=18010,
                 completion_tokens_details=dict(reasoning_tokens=17980))
    item = dict(id="fake", model=MODEL, usage=usage, choices=[
        dict(finish_reason="stop", message=dict(content="甲", reasoning_content="not counted"))])
    event = dict(kind="settle", debit=35990, receipt=digest([MODEL, "fake"]))
    return item, event


class Latency(unittest.TestCase):
    def test_breakdown_and_bytes(self):
        result = metrics(*sample(), 20)
        self.assertEqual((result["answer_bytes"], result["remainder"]), (3, 20))
        self.assertEqual(summary([result])["above_16384"], 1)

    def test_invalid_binding_or_incomplete_usage(self):
        for n in range(6):
            item, event = sample()
            if n == 0:
                item["id"] = "other"
            elif n == 1:
                event["debit"] += 1
            elif n == 2:
                event["kind"] = "reserve"
            elif n == 3:
                item["usage"]["completion_tokens_details"]["reasoning_tokens"] = 18001
                event["debit"] = 36011
            elif n == 4:
                item["choices"][0]["finish_reason"] = "length"
            with self.assertRaises(Denied):
                metrics(item, event, None if n == 5 else 8)

    def test_match_by_identity(self):
        a, b = [metrics(*sample(), t) for t in (10, 30)]
        result = paired({"one": a, "two": b, "three": a}, {"two": a, "one": b})
        self.assertEqual(result["n"], 2)
        self.assertEqual(result["seconds"]["positive"], 1)
        self.assertEqual(result["seconds"]["absolute_median"], 20)
        with self.assertRaises(Denied):
            paired({"one": a}, {"two": b})

    def test_rank_ties(self):
        a = metrics(*sample(), 10)
        data = [a, dict(a, seconds=20, reasoning=50), dict(a, seconds=20, reasoning=60)]
        self.assertEqual(concordance(data)["reasoning"], {"opposite": 2, "tie": 1})
        self.assertEqual(concordance(data)["prompt"], {"tie": 3})

    def test_missingness(self):
        slots = mock_panel()
        reqs = [dict(model=MODEL, max_tokens=16384, index=i, messages=[dict(content="x")])
                for i in range(66)]
        slots = [(*s[:3], digest(req)) for s, req in zip(slots, reqs)]
        data = {s[3]: metrics(*sample(), 2) for i, s in enumerate(slots[:18]) if i not in (12, 17)}
        result = panel(slots, reqs, data)
        self.assertEqual(result["complete"]["A"]["n"], 4)
        self.assertEqual(result["paired"]["B_minus_A"]["n"], 6)
        self.assertEqual(result["paired"]["C_minus_B"]["n"], 4)
        self.assertEqual(result["C_prompt_bytes"]["timeout"]["n"], 2)
        data[slots[12][3]] = data.pop(slots[11][3])
        with self.assertRaises(Denied):
            panel(slots, reqs, data)
