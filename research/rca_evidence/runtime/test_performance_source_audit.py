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

    def ListCodeFiles(self, app_name):
        import json
        self.calls.append(("listing",app_name))
        return json.dumps({"service":app_name,"root":"code/"+app_name,
                           "files":[{"path":"entry.go"},{"path":"helper.go"}]})

    def GetSourceCode(self, app_name, file_path):
        self.calls.append(("source",file_path))
        return "package example" if file_path=="entry.go" else "Error: unavailable"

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
        self.assertEqual(counts["cpu_latency_code_scope_partial_listed_sources_observed"],1)
        self.assertEqual(counts["cpu_latency_listed_source_files"],2)
        self.assertEqual(counts["cpu_latency_observed_source_files"],1)
        self.assertNotIn("entry.go",str(counts))



    def test_positive_context_never_uses_empty_logs_or_wrong_service(self):
        from performance_context_sources import log_context, dependency_context
        import json
        sample='2025-01-01T00:00:00+00:00 {"severity":"warning","message":"rpc error: code = Canceled desc = context canceled"}'
        summary={"total_log_count":10,"total_errors":1,"patterns":[{"count":1,"sample":sample}]}
        self.assertEqual(log_context(json.dumps(summary),summary=True),
                         {"status":"positive_error_summary","signals":["rpc_cancelled"]})
        self.assertEqual(log_context("No error logs found",summary=True)["status"],"unverified")
        self.assertEqual(log_context(dict(summary,total_errors=2),summary=True)["status"],"unverified")
        self.assertEqual(log_context(['{"level":"INFO","message":"NullPointerException"}'])["signals"],[])
        self.assertEqual(log_context(['{"level":"ERROR","message":"NullPointerException"}'])["signals"],
                         ["explicit_runtime_exception"])
        leaf="[Service]: app\n[Upstream (Called By)]: frontend\n[Downstream (Calls)]:\n(None - Leaf Service)"
        self.assertEqual(dependency_context(leaf,"app"),"displayed_leaf")
        self.assertEqual(dependency_context(leaf,"other"),"unverified")
        self.assertEqual(dependency_context(leaf.replace("(None - Leaf Service)","app\n└── dependency"),"app"),
                         "displayed_downstream")


if __name__ == "__main__":
    unittest.main()
