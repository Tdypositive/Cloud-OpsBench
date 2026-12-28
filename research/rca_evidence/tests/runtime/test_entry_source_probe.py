import json
import unittest
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add
from entry_source_probe import probe,select_target


class EntrySource(unittest.TestCase):
    def setUp(self):
        self.l=EvidenceLedger("sandbox")
        self.req=dict(request_method="GET",business_action="Details",entry_service="edge",
                      url="/books/{id}",occurrences=3,raw_error="HTTP 500")
        self.sample={"http.req.method":"GET","http.req.path":"/books/123",
                     "severity":"error","error":"fetch books: rpc error: code = NotFound"}
        self.tree=("[Service]: edge (Entrypoint)\n[Upstream (Called By)]: (User Traffic)\n"
                   "[Downstream (Calls)]:\nedge\n└── books-api")

    def alerts(self):
        add(self.l,"GetAlerts",{},json.dumps(dict(status="has_anomalies",alert_count=1,alerts=[self.req])))

    def logs(self):
        add(self.l,"GetErrorLogs",dict(namespace="sandbox",service_name="edge"),
            json.dumps(dict(total_log_count=4,total_errors=1,
                            patterns=[dict(count=1,sample=json.dumps(self.sample))])))

    def graph(self):
        add(self.l,"GetServiceDependencies",dict(service_name="edge"),self.tree)

    def files(self,*paths):
        add(self.l,"ListCodeFiles",dict(app_name="books-api"),json.dumps(dict(service="books-api",
            root="code/books-api",files=[dict(path=p) for p in paths])))

    def test_progress_and_no_retry(self):
        self.alerts()
        self.assertEqual(probe(self.l)["offer"]["tool"],"GetErrorLogs")
        self.logs()
        self.assertEqual(probe(self.l)["offer"]["tool"],"GetServiceDependencies")
        self.graph()
        self.assertEqual(probe(self.l)["offer"]["arguments"],dict(app_name="books-api"))
        self.files("main.go","books_api.go")
        p=probe(self.l)
        self.assertEqual(p["refs"],[1,2,3,4])
        self.assertEqual(p["offer"]["arguments"]["file_path"],"books_api.go")
        add(self.l,"GetSourceCode",p["offer"]["arguments"],"",error="failed")
        self.assertEqual(probe(self.l)["status"],"unverified")

    def test_ambiguous_files(self):
        self.alerts()
        self.logs()
        self.graph()
        self.files("books_query.go","books_api.go")
        self.assertEqual(probe(self.l)["status"],"no_unique_listed_file")

    def test_indirect(self):
        self.tree=self.tree.replace("└── books-api","└── gateway\n    └── books-api")
        self.alerts()
        self.logs()
        self.graph()
        self.assertEqual(probe(self.l)["status"],"no_unique_direct_target")

    def test_conflict(self):
        self.alerts()
        self.logs()
        self.sample["error"]="other"
        self.logs()
        self.assertNotEqual(probe(self.l)["status"],"offer")

    def test_method(self):
        self.sample["http.req.method"]="POST"
        self.alerts()
        self.logs()
        self.assertNotEqual(probe(self.l)["status"],"offer")

    def test_informational(self):
        self.sample["severity"]="info"
        self.alerts()
        self.logs()
        self.assertNotEqual(probe(self.l)["status"],"offer")

    def test_conflicting_targets(self):
        paths=[("edge","books-api"),("edge","books-search")]
        self.assertIsNone(select_target(paths,[({"books"},{"books"})],set()))

    def test_unrelated(self):
        self.assertIsNone(select_target([("edge","books-api")],[({"books"},{"other"})],set()))

    def test_cancel_only_lexical(self):
        self.sample["error"]="fetch books: rpc error: code = Canceled desc = context canceled"
        self.alerts()
        self.logs()
        self.assertEqual(probe(self.l)["status"],"no_matching_rpc_operation")
        self.assertEqual(probe(self.l,policy="lexical")["status"],"offer")

    def test_timeout(self):
        self.sample["error"]="fetch books: rpc error: code = Unavailable desc = upstream request timeout"
        self.alerts()
        self.logs()
        self.assertEqual(probe(self.l)["status"],"no_matching_rpc_operation")

    def test_require_target_effect(self):
        self.alerts()
        self.logs()
        self.graph()
        self.assertEqual(probe(self.l,policy="corroborated")["status"],"no_target_effect")

    def test_entry_resource_signal(self):
        metric=dict(type="Service",name="edge",status="ABNORMAL",
            time_range="2026-01-01 01:00:00 ~ 2026-01-01 01:02:00",
            evidence=["RESOURCE_SATURATION [cpu_cfs] | Val=1s throttled",
                      "RESOURCE_SATURATION [cpu] | Normal=1 cores -> Current=2 cores (+100%)"])
        add(self.l,"GetAlerts",{},json.dumps(dict(status="has_anomalies",alert_count=2,
                                                   alerts=[self.req,metric])))
        self.assertEqual(probe(self.l)["status"],"entry_pressure_unresolved")
        self.assertEqual(probe(self.l,policy="lexical")["status"],"offer")
