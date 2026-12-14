import json
import unittest
from cdea_source_effect_contrast import contrast_updates,SCOPE,path_limits
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add,listing,manifest

class ContrastTest(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo\n")
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"helper.go"},"package demo\n// helper\n")
        self.seen=set()

    def effect(self,app="demo",message="deadline exceeded"):
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":app},
            json.dumps(dict(total_log_count=3,total_errors=1,patterns=[dict(count=1,sample=message)])))

    def project(self,visible=None,latest=None):
        refs=[e["step"] for e in self.ledger.entries]
        return contrast_updates(self.ledger,refs if visible is None else visible,
                                [dict(ref=refs[-1] if latest is None else latest)],self.seen)["rows"]

    def test_same_app_complete_inputs_delivered_once_without_a_verdict(self):
        self.effect()
        row,=self.project()
        self.assertEqual(row,dict(app="demo",identity_refs=[1],inventory_refs=[2],source_refs=[3,4],
                                  observed_effect_refs=[5],scope=SCOPE))
        self.assertEqual(self.project(),[])

    def test_invisible_identity_inventory_source_or_effect_never_qualifies(self):
        self.effect()
        for missing in range(1,6):
            with self.subTest(missing=missing):
                self.assertEqual(self.project(visible=set(range(1,6))-{missing},latest=4),[])
        self.assertFalse(self.seen)

    def test_cross_app_effect_never_used(self):
        self.effect("another")
        self.assertEqual(self.project(),[])
        self.effect()
        row,=self.project()
        self.assertEqual(row["observed_effect_refs"],[6])

    def test_conflicting_source_or_effect_never_reopens_as_positive(self):
        self.effect()
        self.assertEqual(len(self.project()),1)
        self.effect(message="different positive text in same scope")
        self.assertEqual(self.project(),[])
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package changed")
        self.assertEqual(self.project(),[])

    def test_identical_duplicate_source_never_changes_material_or_multiplies_refs(self):
        self.effect()
        row,=self.project()
        add(self.ledger,"GetSourceCode",{"app_name":"demo","file_path":"main.go"},"package demo\n")
        self.assertEqual(self.project(),[])
        self.seen.clear()
        dup_row,=self.project()
        self.assertEqual(dup_row,row)

    def test_multiple_same_turn_comparison_scopes_do_not_drop_the_third(self):
        self.effect()
        for app in ("another","third"):
            add(self.ledger,"GetAppYAML",{"app_name":app},manifest(app))
            add(self.ledger,"ListCodeFiles",{"app_name":app},listing(app))
            add(self.ledger,"GetSourceCode",{"app_name":app,"file_path":"main.go"},"package "+app+"\n")
            add(self.ledger,"GetSourceCode",{"app_name":app,"file_path":"helper.go"},"package "+app+"\n// helper\n")
            self.effect(app)
        refs=[e["step"] for e in self.ledger.entries]
        groups=contrast_updates(self.ledger,refs,[dict(ref=r) for r in refs],self.seen)
        self.assertEqual([x["app"] for x in groups["rows"]],["another","demo","third"])
        self.assertEqual(groups["omitted"],0)
        self.assertEqual(len(self.seen),3)
        self.assertEqual(contrast_updates(self.ledger,refs,[dict(ref=r) for r in refs],self.seen)["rows"],[])

    def test_path_warning_requires_same_app_alert_and_exact_aggregate_window(self):
        effect=dict(ref=5,source="GetAlerts",window="declared-window")
        q=dict(goal="explain_network_scope_and_mechanism",latency_scopes=["app/demo","app/peer"],
           window="declared-window",basis_refs=[5],
           observability=dict(direct_discriminators=dict(executed_request_path="no_validated_acquisition_path",
                                                        path_scoped_packet_loss_rate="available")))
        row,=path_limits("demo",[effect],[q])
        self.assertEqual(row["unmeasured"],["executed_request_path"])
        self.assertEqual(row["shared_alert_refs"],[5])
        self.assertIn("not_a_direct_path_measurement",row["scope"])
        for mutant in [dict(q,latency_scopes=["app/peer"]),dict(q,window="other-window"),
                       dict(q,basis_refs=[8]),dict(q,goal="unrelated"),dict(q,observability={})]:
            self.assertEqual(path_limits("demo",[effect],[mutant]),[])
        self.assertEqual(path_limits("demo",[dict(effect,source="GetRecentLogs")],[q]),[])

    def test_unrelated_new_read_is_not_fresh_source_or_effect(self):
        self.effect()
        add(self.ledger,"GetRecentLogs",{"namespace":"boutique","service_name":"other"},"[]")
        self.assertEqual(self.project(),[])
        self.assertFalse(self.seen)

if __name__=="__main__":
    unittest.main()
