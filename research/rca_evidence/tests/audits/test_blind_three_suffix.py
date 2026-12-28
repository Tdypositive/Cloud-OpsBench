"""Check boundary, hold, eligibility, identity and ordering without a model."""
import unittest
from unittest.mock import patch

from blind_three_suffix import PID, RUN, RESERVE, check_schedule, digest
from branch_ledger import Denied


class SuffixTests(unittest.TestCase):
    def setUp(self):
        self.reqs = [{"n": i} for i in range(66)]
        ids = list(map(digest, self.reqs))
        self.rows = [({"kind": "target"}, "CBA"[i % 3], i, p) for i, p in enumerate(ids)]
        self.bank = list(enumerate(ids))
        self.events = [dict(kind="claim", approval={"slots": ids}, plan=PID, run=RUN)]
        for i, p in enumerate(ids[:13]):
            for k in (["reserve", "settle"] if i < 12 else ["reserve"]):
                self.events.append(dict(kind=k, plan=PID, run=RUN, index=i, request=p))
        self.snapshot = digest(self.events)
        self.original = digest(ids)
        self.tail = digest(ids[13:])

    def check(self, hold=RESERVE, snapshot=None):
        with patch.multiple("blind_three_suffix", ORIGINAL=self.original, PAYLOADS=self.tail,
                            SNAPSHOT=snapshot or self.snapshot):
            return check_schedule(self.rows, self.bank, self.reqs, self.events, hold)

    def test_exact_suffix(self):
        rows, bank, reqs = self.check()
        self.assertEqual((rows, bank, reqs), (self.rows[13:], self.bank[13:], self.reqs[13:]))

    def test_reject_hold_reset_or_extra_hold(self):
        for held in (0, RESERVE*2):
            with self.assertRaises(Denied):
                self.check(held)

    def test_reject_reserved_suffix_slot(self):
        self.events[-1]["request"] = digest(self.reqs[13])
        with self.assertRaises(Denied):
            self.check(snapshot=digest(self.events))

    def test_reject_different_snapshot(self):
        self.events[1]["index"] = 8
        with self.assertRaises(Denied):
            self.check()

    def test_reject_reorder_duplicate_and_stress(self):
        for arr in (self.bank, self.rows, self.reqs):
            arr[13], arr[14] = arr[14], arr[13]
            with self.assertRaises(Denied):
                self.check()
            arr[13], arr[14] = arr[14], arr[13]
        self.rows[-1][0]["kind"] = "masked"
        with self.assertRaises(Denied):
            self.check()
        self.rows[-1][0]["kind"] = "target"
        self.reqs[13] = self.reqs[12]
        with self.assertRaises(Denied):
            self.check()
