from copy import deepcopy
from datetime import timedelta
from types import SimpleNamespace
import unittest

import overnight_budget as b


class FakeJournal:
    def __init__(self):
        self.version = 0
        self.data = b.empty_ledger()
        self.fail = False

    def read(self):
        return self.version, deepcopy(self.data)

    def write(self, previous, value):
        if self.fail or previous != self.version:
            raise b.BudgetDenied("Unconfirmed CAS")
        self.data = deepcopy(value)
        self.version += 1


class NightBudgetTest(unittest.TestCase):
    def setUp(self):
        self.journal = FakeJournal()
        self.calls = 0
        self.usage = None

    def fake_model(self, **kwargs):
        self.calls += 1
        return SimpleNamespace(usage=self.usage)

    def run_one(self, *, remaining=400, payload=None, route=b.ENDPOINT, model=None):
        return b.call_with_budget(self.journal, model or self.fake_model,
                                  {"model": b.MODEL} if payload is None else payload,
                                  endpoint=route, timeout=300,
                                  now=lambda: b.DEADLINE-timedelta(seconds=remaining))

    def test_all_missing_usage_holds_full_reservation_until_blocked(self):
        for _ in range(b.TOKEN_CAP // b.REQUEST_RESERVATION):
            self.run_one()
        with self.assertRaises(b.BudgetDenied):
            self.run_one()
        self.assertEqual(self.calls, 18)
        self.assertEqual(b.validate(self.journal.data), 18*b.REQUEST_RESERVATION)

    def test_no_provider_call_on_failed_cas(self):
        self.journal.fail = True
        with self.assertRaises(b.BudgetDenied):
            self.run_one()
        self.assertEqual(self.calls, 0)

    def test_wrong_route_or_late_is_denied_before_reservation(self):
        for kwargs in ({"remaining": 330}, {"route": "https://example.org"},
                       {"payload": {"model": b.MODEL, "stream": True}},
                       {"payload": {"model": "different"}},
                       {"payload": {"model": b.MODEL, "n": 2}},
                       {"payload": {"model": b.MODEL, "extra_body": {"model": "different"}}}):
            with self.assertRaises(b.BudgetDenied):
                self.run_one(**kwargs)
        self.assertEqual(self.journal.version, 0)
        self.assertEqual(self.calls, 0)

    def test_timeout_does_not_return_reserved_capacity_to_next_worker(self):
        def timeout(**kwargs):
            raise TimeoutError()
        with self.assertRaises(TimeoutError):
            self.run_one(model=timeout)
        self.assertEqual(b.validate(self.journal.data), b.REQUEST_RESERVATION)
        self.run_one()
        self.assertEqual(b.validate(self.journal.data), 2*b.REQUEST_RESERVATION)

    def test_settlement_counts_thought_conservatively(self):
        self.usage = {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28,
                      "completion_tokens_details": {"reasoning_tokens": 5}}
        self.run_one()
        self.assertEqual(b.validate(self.journal.data), 33)
        self.assertTrue(self.journal.data["requests"][0]["settled"])

    def test_inconsistent_usage_does_not_settle(self):
        self.usage = {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 27,
                      "completion_tokens_details": {"reasoning_tokens": 5}}
        self.run_one()
        self.assertEqual(b.validate(self.journal.data), b.REQUEST_RESERVATION)


if __name__ == "__main__":
    unittest.main()
