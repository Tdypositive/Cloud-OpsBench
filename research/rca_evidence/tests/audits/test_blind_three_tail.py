"""No model client and no live registration."""
import unittest
from unittest.mock import patch

from blind_three_tail import PID, NEW, RESERVE, remaining, simulate, digest
from branch_ledger import Denied
from test_blind_three_main import mock_panel


class TailTests(unittest.TestCase):
    def test_cap_before_final(self):
        charges = [100]*48
        self.assertEqual(simulate(charges, RESERVE+4700)["settled"], 48)
        out = simulate(charges, RESERVE+4699)
        self.assertEqual((out["stop"], out["settled"], out["held"]), ("cap", 47, 0))

    def test_every_interruption(self):
        for i in range(1,49):
            out = simulate([30]*48, RESERVE+2000, i)
            self.assertEqual(out["settled"], i-1)
            self.assertEqual(out["debit"], (i-1)*30)
            self.assertEqual(out["held"], RESERVE)

    def test_old_requests_and_stress(self):
        reqs = [{"n": i} for i in range(66)]
        keys = list(map(digest, reqs))
        slots = [(*s[:3], k) for s,k in zip(mock_panel(), keys)]
        bank = [(s[2], "") for s in slots]
        events = [dict(kind="reserve", plan=PID if i < 13 else NEW, request=k)
                  for i,k in enumerate(keys[:18])]
        def select(held=2*RESERVE):
            with patch.multiple("blind_three_tail", SNAPSHOT=digest(events),
                                PAYLOADS=digest(keys), TAIL=digest(keys[18:])):
                return remaining(slots, bank, reqs, events, held)
        self.assertEqual(select()[2], reqs[18:])
        with self.assertRaises(Denied):
            select(RESERVE)
        events.append(dict(kind="reserve", plan=NEW, request=keys[18]))
        with self.assertRaises(Denied):
            select()
        events.pop()
        slots[-1][0]["kind"] = "natural"
        with self.assertRaises(Denied):
            select()
