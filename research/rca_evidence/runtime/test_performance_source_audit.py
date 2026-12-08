import unittest
from performance_source_audit import audit_case, source_status


class NativeFixture:
    def __init__(self, alert):
        self.alert = alert
        self.calls = []

    def GetAlerts(self):
        return self.alert

    def GetAppYAML(self, app_name):
        self.calls.append(("yaml", app_name))
        return "kind: Deployment"

    def GetErrorLogs(self, namespace, service_name):
        self.calls.append(("errors", service_name))
        return "No error logs found for example in demo namespace."

    def GetRecentLogs(self, namespace, service_name, lines):
        self.calls.append(("logs", service_name))
        return ["captured log"]

    def GetServiceDependencies(self, service_name):
        self.calls.append(("dependencies", service_name))
        return "[Service]: example"

    def DescribeResource(self, resource_type, name, namespace):
        self.calls.append(("node", name))
        return "Name: worker"


class PerformanceSourceAuditTest(unittest.TestCase):
    def alert(self, kind="Service", name="example"):
        return {"type": kind, "name": name, "status": "ABNORMAL",
                "time_range": "2025-01-01 00:00:00 ~ 2025-01-01 00:01:00",
                "evidence": ["LATENCY_DEGRADATION [Slow Response] | increased"]}

    def test_scoped_deduplicated_native_reads(self):
        rows = [self.alert(), self.alert(), self.alert("Node", "worker")]
        native = NativeFixture({"status": "has_anomalies", "alert_count": 3, "alerts": rows})
        report = audit_case(native, "demo")
        self.assertEqual(report["target_counts"], {"app": 1, "node": 1})
        self.assertEqual(report["categories"], {"service_latency": 1})
        self.assertEqual(len(native.calls), 5)
        self.assertEqual(report["sources"]["error_logs:unverified_return"], 1)
        self.assertEqual(report["target_source_opportunities"]["app_config_dependency_log"], 1)
        self.assertNotIn("example", str(report))
        self.assertNotIn("worker", str(report))

    def test_invalid_alert_never_guesses_targets(self):
        native = NativeFixture({"status": "has_anomalies", "alert_count": 2, "alerts": [self.alert()]})
        self.assertEqual(audit_case(native, "demo")["alert_status"], "unparsed_or_no_verified_alert")
        self.assertEqual(native.calls, [])

    def test_source_presence_not_absence_or_proof(self):
        for value in (None, "", [], {}, "No recent logs found for example in demo namespace."):
            self.assertNotEqual(source_status(value), "observed")
        self.assertEqual(source_status("anything", "ValueError"), "native_exception")



    def test_numeric_case_and_target_counts_do_not_double_count_duplicate_rows(self):
        row=self.alert()
        row["evidence"]=[
            "RESOURCE_SATURATION [cpu_cfs] | Val=1.2s throttled",
            "RESOURCE_SATURATION [cpu] | Normal=0.02 cores -> Current=0.2 cores (+900.0%)",
            "LATENCY_DEGRADATION [Slow Response] | p95latency: Normal=2ms -> Current=10ms (+400.0%) | Peak=20ms"]
        native=NativeFixture({"status":"has_anomalies","alert_count":2,"alerts":[row,row]})
        counts=audit_case(native,"demo")["target_source_opportunities"]
        for key in ("numeric_cpu_mechanism_indication","numeric_cpu_latency_coobservation",
                    "case_with_numeric_cpu_mechanism","case_with_numeric_cpu_latency"):
            self.assertEqual(counts[key],1)


if __name__ == "__main__":
    unittest.main()
