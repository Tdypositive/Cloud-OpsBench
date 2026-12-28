import unittest
import json
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add,manifest
from test_cdea_dependency_plan import alert
from cdea_comparison_inputs import comparison_inputs,comparison_inputs_prompt,resource_configuration


def configured():
    return json.dumps({"kind":"Deployment","metadata":{"name":"demo","namespace":"boutique"},
        "spec":{"template":{"spec":{"containers":[
          {"name":"a","resources":{"requests":{"cpu":"100m","memory":"64Mi"},"limits":{"cpu":"500m","memory":"128Mi"}}},
          {"name":"b","resources":{"limits":{"memory":"1Gi","cpu":"invalid"}}}]}}}})


class ComparisonInputTests(unittest.TestCase):
    def test_per_container_units_without_inferred_usage(self):
        ledger=EvidenceLedger("boutique")
        alert(ledger)
        add(ledger,"GetAppYAML",{"app_name":"demo"},configured())
        row,=comparison_inputs(ledger)["applications"]
        item,=row["inputs"]
        self.assertEqual(item["ref"],2)
        self.assertEqual(item["containers"],[
            {"container_index":0,"requests_cpu_cores":"0.1","requests_memory_bytes":"67108864",
             "limits_cpu_cores":"0.5","limits_memory_bytes":"134217728"},
            {"container_index":1,"limits_memory_bytes":"1073741824"}])
        self.assertIn("not_runtime_usage",item["scope"])
        self.assertIn("not_causal_proof",comparison_inputs(ledger)["scope"])
        self.assertEqual(len(ledger.entries),2)

    def test_no_unobserved_scope_or_invalid_namespace(self):
        ledger=EvidenceLedger("boutique")
        self.assertEqual(comparison_inputs_prompt(ledger),"")
        add(ledger,"GetAppYAML",{"app_name":"demo"},configured())
        self.assertIsNone(comparison_inputs(ledger))
        self.assertEqual(resource_configuration(configured(),"foreign","demo"),[])
        self.assertEqual(resource_configuration(configured(),"boutique","foreign"),[])

    def test_conflicting_configuration_not_used(self):
        ledger=EvidenceLedger("boutique")
        alert(ledger)
        add(ledger,"GetAppYAML",{"app_name":"demo"},configured())
        add(ledger,"GetAppYAML",{"app_name":"demo"},configured().replace("128Mi","256Mi"))
        self.assertIsNone(comparison_inputs(ledger))

    def test_scoped_topology_only_with_matching_app(self):
        ledger=EvidenceLedger("boutique")
        alert(ledger)
        add(ledger,"GetAppYAML",{"app_name":"demo"},configured())
        add(ledger,"GetServiceDependencies",{"service_name":"demo"},
            "[Service]: demo\n[Upstream (Called By)]: caller\n[Downstream (Calls)]:\n(None - Leaf Service)")
        add(ledger,"GetServiceDependencies",{"service_name":"foreign"},
            "[Service]: foreign\n[Upstream (Called By)]: caller\n[Downstream (Calls)]:\n(None - Leaf Service)")
        data=comparison_inputs(ledger)
        row,=data["applications"]
        self.assertEqual({x["ref"] for x in row["inputs"]},{2,3})
        self.assertNotIn("foreign",comparison_inputs_prompt(ledger))

    def test_conflicting_logs_not_interpreted_as_negative(self):
        ledger=EvidenceLedger("boutique")
        alert(ledger)
        add(ledger,"GetAppYAML",{"app_name":"demo"},configured())
        args={"namespace":"boutique","service_name":"demo"}
        add(ledger,"GetRecentLogs",args,json.dumps([json.dumps({"level":"error","message":"TypeError"})]))
        add(ledger,"GetRecentLogs",args,json.dumps([json.dumps({"level":"error","message":"ReferenceError"})]))
        row,=comparison_inputs(ledger)["applications"]
        self.assertEqual(row["conflicting_requests_withheld"],1)
        self.assertEqual([x["ref"] for x in row["inputs"]],[2])
        self.assertIn("not negative evidence",comparison_inputs_prompt(ledger))


if __name__=="__main__":
    unittest.main()
