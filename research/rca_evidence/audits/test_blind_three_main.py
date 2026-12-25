"""Phase 66 offline controls. Never dispatch."""
import unittest
from copy import deepcopy
from unittest.mock import patch

from blind_three_arm import schedule
from blind_three_main import MODEL, RESERVE, digest, dump, main_only, reconcile, text_id
from branch_ledger import Denied
from test_blind_three_arm import row


def mock_panel():
    rows = [row(i) for i in range(22)]
    for i, r in enumerate(rows):
        r["case"] = (i % 15,)
    return schedule(rows)


def fake():
    slots = mock_panel()[:3]
    approval = dict(plan="demo", calls=3, reserve=RESERVE, slots=[s[3] for s in slots],
                    batch_cap=RESERVE+500)
    def event(kind, **extra):
        return dict(kind=kind, plan="demo", run="44", **extra)
    events = [event("claim", approval=approval)]
    raw = []
    for i, (_, arm, _, pid) in enumerate(slots):
        usage = dict(prompt_tokens=100, completion_tokens=100, total_tokens=200,
                     completion_tokens_details=dict(reasoning_tokens=50))
        raw.append(dict(id=arm, model=MODEL, usage=usage, choices=[dict(finish_reason="stop",
                        message=dict(content="{}"))]))
        events.append(event("reserve", index=i, request=pid, slot=pid))
        events.append(event("settle", index=i, request=pid, receipt=digest([MODEL,arm]), debit=250))
    return slots, approval, events, "44", raw


class MainTests(unittest.TestCase):
    def test_order_and_partition(self):
        slots = mock_panel()
        with patch("blind_three_main.ORDER", text_id(dump([s[2] for s in slots]))), \
             patch("blind_three_main.PAYLOADS", digest([s[3] for s in slots])):
            self.assertEqual(len(main_only(slots)[2]), 66)
            for bad in [slots[:-1], slots[::-1], slots + slots[:1]]:
                with self.assertRaises(Denied):
                    main_only(bad)
            slots[0][0]["kind"] = "natural"
            with self.assertRaises(Denied):
                main_only(slots)

    def test_receipts_and_peak(self):
        replies, totals = reconcile(*fake())
        self.assertEqual(len(replies), 3)
        self.assertEqual((totals["debit"], totals["peak"], totals["held"]), (750, RESERVE+500, 0))

    def test_open_hold(self):
        slots, a, events, run, raw = fake()
        replies, totals = reconcile(slots, a, events[:-3], run, raw[:1])
        self.assertEqual((len(replies), totals["held"], totals["unreserved"]), (1, RESERVE, 1))

    def test_wrong_receipt_usage_order_run_limit(self):
        for fault in range(6):
            slots, a, events, run, raw = deepcopy(fake())
            if fault == 0:
                raw[1]["id"] = raw[0]["id"]
            elif fault == 1:
                raw[0]["usage"]["total_tokens"] += 1
            elif fault == 2:
                events[1], events[3] = events[3], events[1]
            elif fault == 3:
                run = "43"
            elif fault == 4:
                a["batch_cap"] -= 1
            else:
                raw.reverse()
            with self.assertRaises(Denied):
                reconcile(slots, a, events, run, raw)

    def test_partial_output_does_not_become_choice(self):
        args = fake()
        args[-1][1]["choices"][0]["finish_reason"] = "length"
        replies, totals = reconcile(*args)
        self.assertIsNone(replies[1]["text"])
        self.assertEqual(totals["settled"], 3)
