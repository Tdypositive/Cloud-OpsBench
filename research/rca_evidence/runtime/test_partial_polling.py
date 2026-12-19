import json
import unittest
from test_asrs_code_defect import add, listing, manifest
from evidence_ledger import EvidenceLedger
from cdea_source_effect_contrast import contrast_updates
from asrs_code_defect import code_conditions
from code_semantic_review import prepare_packet


class PartialPolling(unittest.TestCase):
    def setUp(self):
        self.l=EvidenceLedger("boutique")
        self.seen=set()
        add(self.l,"GetAppYAML",{"app_name":"demo"},manifest())
        add(self.l,"ListCodeFiles",{"app_name":"demo"},listing())
        add(self.l,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps(dict(total_log_count=20,total_errors=1,
                            patterns=[dict(count=1,sample="request deadline exceeded")])))
        self.src="package main\nfunc f(){ for time.Since(t)<wait {} }"

    def read(self, text, path="main.go"):
        add(self.l,"GetSourceCode",{"app_name":"demo","file_path":path},text)

    def view(self, refs=None):
        n=len(self.l.entries)
        return contrast_updates(self.l,range(1,n+1) if refs is None else refs,
                                [dict(ref=n)],self.seen)["rows"]

    def test_positive_only(self):
        self.read(self.src)
        row,=self.view()
        self.assertEqual(row["source_refs"],[4])
        self.assertEqual(row["listed_count"],2)
        self.assertEqual(self.view(),[])
        c,i=code_conditions(self.l,dict(root_cause="code_busy_loop",fault_object="app/demo"),observable=True)
        self.assertIsNone(prepare_packet(self.l,c,i)["packet"])
        self.assertEqual(c.conditions["M"],"unknown")

    def test_no_binding_or_hidden_input(self):
        self.read(self.src)
        for missing in range(1,5):
            self.assertEqual(self.view(set(range(1,5))-{missing}),[])

    def test_conflict(self):
        self.read(self.src)
        self.read("package main")
        self.assertEqual(self.view(),[])

    def test_ordinary(self):
        self.read("package main\nfunc f(){for { work() }}")
        self.assertEqual(self.view(),[])

    def test_duplicate_then_complete(self):
        self.read(self.src)
        self.assertTrue(self.view())
        self.read(self.src)
        self.assertFalse(self.view())
        self.read("package main","helper.go")
        self.assertEqual(self.view()[0]["scope"],"same_app_inputs_not_execution_or_causality")

    def test_unlisted(self):
        self.read(self.src,"other.go")
        self.assertFalse(self.view())
