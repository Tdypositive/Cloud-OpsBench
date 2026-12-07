import unittest
from datetime import datetime
from types import SimpleNamespace

from asrs_receipts import guard_receipt_assessor


class ReceiptGuardTests(unittest.TestCase):
    def setUp(self):
        self.report = {"namespace": "shop", "request_id": "r1", "target": "front",
                       "window_start": "2026-12-07T00:00:00+00:00",
                       "window_end": "2026-12-07T00:01:00+00:00"}
        self.ledger = SimpleNamespace(namespace="shop", rows={"ReadReport": [(None, self.report)], "ReadRequest": []})
        self.quota = SimpleNamespace(REQUEST_TOOL="ReadRequest", only=lambda ledger, tool: ledger.rows[tool],
                                     instant=lambda s: datetime.fromisoformat(s) if s else None,
                                     Assessment=lambda status, known, proof: SimpleNamespace(status=status, known=known, proof=proof))
        self.calls = 0

        def original(ledger):
            self.calls += 1
            return self.quota.Assessment("supported", frozenset({"request"}), {})

        self.guard = guard_receipt_assessor(self.quota, original)

    def add(self, code, ref, **changes):
        raw = {"request_id": "r1", "namespace": "shop", "application": "front", "capture": "c1",
               "observation_id": "audit1", "timestamp": "2026-12-07T00:00:30+00:00", "http_status": code}
        raw.update(changes)
        row = SimpleNamespace(id=ref, arguments={"request_id": "r1", "namespace": "shop"})
        self.ledger.rows["ReadRequest"].append((row, raw))
        return row

    def test_conflict_blocks_original(self):
        self.add(200, 1)
        self.add(503, 2)
        result = self.guard(self.ledger)
        self.assertEqual(result.status, "competing")
        self.assertEqual(self.calls, 0)
        self.assertEqual(result.known, frozenset())
        self.assertEqual(result.proof["conflicts"][0]["responses"], [
            {"http_status": 200, "refs": [1]}, {"http_status": 503, "refs": [2]}])

    def test_distinct_audit_ids_same_request(self):
        self.add(200, 1)
        self.add(503, 2, observation_id="audit2")
        self.assertEqual(self.guard(self.ledger).status, "competing")

    def test_equivalent_code_delegates(self):
        self.add(503, 1)
        self.add(503, 2)
        self.assertEqual(self.guard(self.ledger).status, "supported")
        self.assertEqual(self.calls, 1)

    def test_cross_capture_not_combined(self):
        self.add(503, 1)
        self.add(200, 2, capture="c2")
        self.assertEqual(self.guard(self.ledger).status, "supported")

    def test_report_capture_bounds_conflict(self):
        self.report["capture"] = "c1"
        self.add(503, 1)
        self.add(200, 2, capture="c2")
        self.add(503, 3, capture="c2")
        self.assertEqual(self.guard(self.ledger).status, "supported")

    def test_outside_window_not_combined(self):
        self.add(503, 1)
        self.add(200, 2, timestamp="2026-12-07T00:02:00+00:00")
        self.assertEqual(self.guard(self.ledger).status, "supported")

    def test_other_request_target_or_namespace_not_combined(self):
        self.add(503, 1)
        self.add(200, 2, request_id="r2")
        self.add(200, 3, application="other")
        self.add(200, 4, namespace="other")
        self.assertEqual(self.guard(self.ledger).status, "supported")

    def test_invalid_fields_not_combined(self):
        self.add(503, 1)
        self.add(200, 2, observation_id="")
        self.add(200, 3, capture="")
        self.add("200", 4)
        self.add(103, 6)
        self.add(200, 5).arguments = {}
        self.assertEqual(self.guard(self.ledger).status, "supported")

    def test_missing_context_delegates(self):
        self.ledger.rows["ReadReport"] = []
        self.assertEqual(self.guard(self.ledger).status, "supported")

    def test_guard_idempotent(self):
        self.assertIs(guard_receipt_assessor(self.quota, self.guard), self.guard)


if __name__ == "__main__":
    unittest.main()
