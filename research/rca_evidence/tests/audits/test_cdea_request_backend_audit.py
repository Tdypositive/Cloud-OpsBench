import json
import unittest
from cdea_request_backend_audit import summarize


class RequestAuditTests(unittest.TestCase):
    def alert(self,error):
        return dict(status="has_anomalies",alert_count=1,alerts=[dict(request_method="GET",
            business_action="browse",entry_service="front",url="/",occurrences=1,raw_error=error)])

    def test_exact_typed_join_requires_namespace_and_pod(self):
        req="request-diagnostic-0001"
        alert=self.alert(json.dumps(dict(request_id=req)))
        logs=[dict(requestId=req,pod_name="replica-1",namespace="demo"),
              dict(trace_id=req,pod_name="replica-2",namespace="demo")]
        result=summarize([alert],logs,{("demo","replica-1")})
        self.assertEqual(result["structured_failure_ids"],1)
        self.assertEqual(result["shared_structured_failure_and_log_ids"],1)
        self.assertEqual(result["shared_ids_with_independently_observed_pod"],1)
        self.assertEqual(summarize([alert],logs,set())["shared_ids_with_independently_observed_pod"],0)

    def test_plain_text_and_service_names_do_not_join(self):
        req="request-diagnostic-0001"
        text=self.alert("failed trace_id="+req)
        logs=[dict(trace_id=req,pod_name="replica-1",namespace="demo")]
        result=summarize([text],logs,{("demo","replica-1")})
        self.assertEqual(result["failure_rows_with_id_text_marker"],1)
        self.assertEqual(result["shared_ids_with_independently_observed_pod"],0)
        result=summarize([self.alert(json.dumps(dict(trace_id=req)))],
                         [dict(trace_id=req,service_name="front")],{("demo","front")})
        self.assertEqual(result["shared_structured_failure_and_log_ids"],1)
        self.assertEqual(result["shared_ids_with_independently_observed_pod"],0)
