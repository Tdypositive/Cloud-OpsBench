import unittest
from dataclasses import make_dataclass
from datetime import datetime
from types import SimpleNamespace

from asrs_quota_conditions import trace


class QuotaConditionsTest(unittest.TestCase):
    def setUp(self):
        self.time = "2026-12-07T00:00:30+00:00"
        self.report = dict(namespace="shop", request_id="r1", target="front", capture="c1",
                           window_start="2026-12-07T00:00:00+00:00", window_end="2026-12-07T00:01:00+00:00")
        self.request = dict(namespace="shop", request_id="r1", application="front", capture="c1",
                            observation_id="req", timestamp=self.time, service_uid="svc",
                            http_status=503, failure_reason="downstream_no_eligible_backend")
        self.backend = dict(namespace="shop", capture="c1", observation_id="backend", timestamp=self.time,
                            service_uid="svc", selected_deployment_uids=["dep"], active_replicaset_uid="rs",
                            blocking_attempt_id="a1", desired_replicas=1, ready_replicas=0, usable_endpoints=0)
        self.ledger = SimpleNamespace(namespace="shop", rows={
            "ReadReport": [(self.record(0), self.report)], "ReadObservedBackend": [(self.record(1), self.backend)],
            "GetRequestAudit": [(self.record(2, request_id="r1", namespace="shop"), self.request)]})
        self.attempt = make_dataclass("Attempt", "observation_id attempt_id capture namespace deployment_uid replicaset_uid timestamp verdict message".split(), frozen=True)
        self.admissions = [(3, self.attempt("a1", "a1", "c1", "shop", "dep", "rs", self.time, "pod_create_rejected", "pods"))]
        self.quota = SimpleNamespace(FAULT="namespace_pod_quota_exceeded", REQUEST_TOOL="GetRequestAudit",
            only=lambda ledger, tool: ledger.rows.get(tool, []), instant=lambda s: datetime.fromisoformat(s) if s else None,
            BackendState=make_dataclass("Backend", list(self.backend)),
            quota_events=lambda msg: [{"dimension": d, "exceeds": True} for d in msg.split()])

    @staticmethod
    def record(id, **arguments):
        return SimpleNamespace(id=id, arguments=arguments)

    def findings(self):
        result = trace(self.ledger, self.quota, lambda ledger, backend: self.admissions)
        return result, {k: v["verdict"] for k, v in result["conditions"].items()}

    def test_complete_path_does_not_imply_exclusion(self):
        result, v = self.findings()
        self.assertEqual(v, dict(B="supported", M="supported", L="supported", X="unknown"))
        self.assertEqual(result["conditions"]["B"]["positive"], [0, 1, 2, 3])
        self.assertEqual(result["conditions"]["M"]["positive"], [0, 1, 3])

    def test_missing_request_does_not_erase_local_mechanism(self):
        self.ledger.rows["GetRequestAudit"] = []
        _, v = self.findings()
        self.assertEqual(v, dict(B="unknown", M="supported", L="unknown", X="unknown"))

    def test_success_refutes_link_not_historical_mechanism(self):
        self.request.update(http_status=200, failure_reason="successful_response")
        _, v = self.findings()
        self.assertEqual(v, dict(B="supported", M="supported", L="refuted", X="unknown"))

    def test_other_mechanism_does_not_erase_binding_or_link(self):
        from dataclasses import replace
        self.admissions = [(3, replace(self.admissions[0][1], message="cpu"))]
        result, v = self.findings()
        self.assertEqual(v, dict(B="supported", M="unknown", L="supported", X="refuted"))
        self.assertEqual(result["other_exceeded_dimensions"], ["cpu"])

    def test_mixed_dimensions_refute_unique_exclusion(self):
        from dataclasses import replace
        self.admissions = [(3, replace(self.admissions[0][1], message="pods cpu"))]
        result, v = self.findings()
        self.assertEqual(v["M"], "supported")
        self.assertEqual(v["X"], "refuted")
        self.assertEqual(result["other_exceeded_dimensions"], ["cpu"])
        self.assertEqual(result["conditions"]["X"]["negative"], [0, 1, 2, 3])
        self.assertEqual(result["competitors"]["namespace_cpu_quota_exceeded"]["verdict"], "supported")
        self.assertEqual(result["competitors"]["missing_service_account"]["verdict"], "unknown")

    def test_competitor_without_current_link_is_not_supported(self):
        from dataclasses import replace
        self.admissions = [(3, replace(self.admissions[0][1], message="pods cpu"))]
        self.request.update(http_status=200, failure_reason="successful_response")
        result, v = self.findings()
        self.assertEqual(v["L"], "refuted")
        self.assertEqual(v["X"], "unknown")
        self.assertEqual(result["competitors"]["namespace_cpu_quota_exceeded"]["verdict"], "unknown")

    def test_unmapped_dimension_does_not_establish_rival(self):
        from dataclasses import replace
        self.admissions = [(3, replace(self.admissions[0][1], message="pods requests.storage"))]
        result, v = self.findings()
        self.assertEqual(v["X"], "unknown")
        self.assertEqual(result["competitors"]["quota_dimension:requests.storage"]["verdict"], "unknown")

    def test_wrong_uid_and_capture(self):
        self.request["service_uid"] = "other"
        _, v = self.findings()
        self.assertEqual(v["B"], "unknown")
        self.assertEqual(v["L"], "unknown")
        self.backend["capture"] = "c2"
        _, v = self.findings()
        self.assertEqual(v["M"], "unknown")

    def test_request_conflict_not_a_positive_link(self):
        self.ledger.rows["GetRequestAudit"].append((self.record(4, request_id="r1", namespace="shop"),
            self.request | {"http_status": 200, "failure_reason": "successful_response"}))
        result, v = self.findings()
        self.assertEqual(v["L"], "conflict")
        self.assertEqual(v["B"], "conflict")
        self.assertEqual(v["M"], "supported")
        self.assertEqual(result["conditions"]["L"]["source_conflicts"], [2, 4])
        self.assertEqual(result["conditions"]["L"]["positive"], [])
        self.assertEqual(result["conditions"]["L"]["negative"], [])
        self.assertIn("conflicting_request_receipts", result["issues"])

    def test_admission_conflict_blocks_mechanism_and_binding(self):
        from dataclasses import replace
        self.admissions.append((4, replace(self.admissions[0][1], message="cpu")))
        result, v = self.findings()
        self.assertEqual(v["M"], "conflict")
        self.assertEqual(v["B"], "conflict")
        self.assertEqual(v["L"], "conflict")
        self.assertEqual(result["conditions"]["M"]["source_conflicts"], [3, 4])
        self.assertIn("conflicting_admission_receipts", result["issues"])
        self.assertEqual(result["admission_conflict_refs"], [3, 4])

    def test_future_admission_is_not_local_evidence(self):
        from dataclasses import replace
        self.admissions = [(3, replace(self.admissions[0][1], timestamp="2026-12-07T00:00:31+00:00"))]
        _, v = self.findings()
        self.assertEqual(v["M"], "unknown")
        self.assertEqual(v["L"], "unknown")

    def test_time_and_backend_counts_are_linkage_not_binding(self):
        self.backend["timestamp"] = "2026-12-07T00:00:31+00:00"
        _, v = self.findings()
        self.assertEqual(v["B"], "supported")
        self.assertEqual(v["L"], "unknown")
        self.backend["timestamp"] = self.time
        self.backend["usable_endpoints"] = 1
        _, v = self.findings()
        self.assertEqual(v["L"], "unknown")


class ShadowHookTest(unittest.TestCase):
    def test_assessment_result_unchanged_and_trace_recorded(self):
        from asrs import incident_hooks
        original = object()

        class ArchivedHook:
            def __init__(self, *, reuse):
                self.events = [{}]
                self.assess_current = lambda ledger: original

        fixture = QuotaConditionsTest()
        fixture.setUp()
        receipts = SimpleNamespace(ReceiptASRS=ArchivedHook, quota=fixture.quota,
                                   admission_receipts=lambda ledger, backend: fixture.admissions)
        legacy = object()
        engine = SimpleNamespace(receipts=receipts, target=SimpleNamespace(CanonicalQuotaASRS=legacy))
        hook = incident_hooks(engine)()
        self.assertIs(hook.assess_current(fixture.ledger), original)
        self.assertEqual(hook.events[0]["asrs_shadow"][0]["conditions"]["X"]["verdict"], "unknown")
        self.assertIs(incident_hooks(engine, legacy=True), legacy)
        receipts.admission_receipts = lambda *args: 1 / 0
        self.assertIs(hook.assess_current(fixture.ledger), original)
        self.assertEqual(hook.events[0]["asrs_shadow"][1], {"trace_error": "ZeroDivisionError"})


if __name__ == "__main__":
    unittest.main()
