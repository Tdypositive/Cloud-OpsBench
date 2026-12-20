import json
import unittest
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add,listing
from asrs_code_defect import listed_source_inquiries
from cdea_diagnostic_goals import relevant_listed_sources,local_code_effect_scopes
from source_continuation import continuation


class ContinuationTests(unittest.TestCase):
    def setUp(self):
        self.request=dict(request_method="GET",business_action="Details",entry_service="edge",
                          url="/books/{id}",occurrences=3,raw_error="HTTP 500")
        self.sample={"http.req.method":"GET","http.req.path":"/books/123",
                     "error":"failed to retrieve books: rpc error: code = NotFound"}
        self.metric=dict(type="Service",name="inventory",status="ABNORMAL",
            time_range="2026-01-01 01:00:00 ~ 2026-01-01 01:02:00",
            evidence=["LATENCY_DEGRADATION [Slow Response] | elevated"])

    def build(self,metric=False,source=True):
        l=EvidenceLedger("sandbox")
        rows=[self.request]+([self.metric] if metric else [])
        add(l,"GetAlerts",{},json.dumps(dict(status="has_anomalies",alert_count=len(rows),alerts=rows)))
        add(l,"GetErrorLogs",dict(namespace="sandbox",service_name="edge"),
            json.dumps(dict(total_log_count=4,total_errors=1,patterns=[dict(count=1,sample=json.dumps(self.sample))])))
        add(l,"ListCodeFiles",dict(app_name="inventory"),listing("inventory").replace("helper.go","books_api.go"))
        if source:
            add(l,"GetSourceCode",dict(app_name="inventory",file_path="main.go"),"package demo")
        if "severity" not in self.sample:
            self.assertEqual(local_code_effect_scopes(l),{"edge"})
        return l

    def test_route_and_operation(self):
        l=self.build()
        self.assertEqual(continuation(l,"inventory",{"edge"}),{"books_api.go"})
        self.assertTrue(relevant_listed_sources(l,listed_source_inquiries(l)))

    def test_inventory_only(self):
        l=self.build(True,False)
        self.assertFalse(relevant_listed_sources(l,listed_source_inquiries(l)))

    def test_wrong_method(self):
        self.sample["http.req.method"]="POST"
        l=self.build()
        self.assertFalse(relevant_listed_sources(l,listed_source_inquiries(l)))

    def test_wrong_path(self):
        self.sample["http.req.path"]="/other/123"
        l=self.build()
        self.assertFalse(relevant_listed_sources(l,listed_source_inquiries(l)))

    def test_unrelated_operation(self):
        self.sample["error"]="retrieve orders: rpc error: books"
        l=self.build()
        self.assertFalse(relevant_listed_sources(l,listed_source_inquiries(l)))

    def test_same_app_effect(self):
        self.request["url"]="/details/{id}"
        self.sample["http.req.path"]="/details/123"
        l=self.build(True)
        self.assertEqual(continuation(l,"inventory",{"edge"}),{"books_api.go"})

    def test_auto_read_insufficient(self):
        l=self.build(True)
        l.entries[-1]["step"]=l.steps[-1].step_id=-1
        self.assertFalse(relevant_listed_sources(l,listed_source_inquiries(l)))

    def test_source_conflict(self):
        l=self.build(True)
        add(l,"GetSourceCode",dict(app_name="inventory",file_path="main.go"),"package other")
        self.assertIsNone(continuation(l,"inventory",{"edge"}))

    def test_local_effect_alone_not_enough(self):
        self.sample["error"]="failed to retrieve orders: rpc error: books"
        l=self.build(True)
        self.assertFalse(relevant_listed_sources(l,listed_source_inquiries(l)))

    def test_info_sample(self):
        self.sample["severity"]="info"
        self.sample["message"]="request error"
        l=self.build(True,False)
        add(l,"GetSourceCode",dict(app_name="inventory",file_path="main.go"),"package demo")
        self.assertIsNone(continuation(l,"inventory",{"edge"}))
