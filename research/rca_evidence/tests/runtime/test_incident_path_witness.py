import json
import unittest
from hashlib import sha256
from incident_path_witness import directed_paths,witnesses,cites_witness

def receipt(ref,tool,args,raw):
    return {"ref":ref,"tool":tool,"arguments":args,"observation":raw,
            "observation_sha256":sha256(raw.encode()).hexdigest()}

def tree(root,body):
    return f"[Service]: {root} (Entrypoint)\n[Upstream (Called By)]: none\n[Downstream (Calls)]:\n{root}\n"+body

def alert(entry="entry"):
    return json.dumps({"status":"has_anomalies","alert_count":1,"alerts":[
        {"request_method":"GET","business_action":"fetch","entry_service":entry,
         "url":"/items","occurrences":2,"raw_error":"Request to demo failed"}]})

class IncidentPathWitnessTests(unittest.TestCase):
    def setUp(self):
        self.rows=[receipt(1,"GetAlerts",{},alert()),
                   receipt(2,"GetServiceDependencies",{"service_name":"entry"},
                           tree("entry","├── other\n└── intermediate\n    └── demo"))]
        self.citations=[{"ref":1,"role":"incident","quote":"Request to demo failed"},
                        {"ref":2,"role":"linkage","quote":"    └── demo"}]

    def test_multihop_path_and_positive_request_error(self):
        out=witnesses(self.rows,"demo")
        self.assertEqual([w["path"] for w in out],[["entry","intermediate","demo"]])
        self.assertTrue(cites_witness(self.rows,"demo",self.citations))

    def test_reverse_and_unrelated_name_not_path(self):
        reverse=receipt(3,"GetServiceDependencies",{"service_name":"demo"},tree("demo","└── entry"))
        self.assertFalse(witnesses([self.rows[0],reverse],"demo"))
        unrelated=receipt(2,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── demo-other"))
        self.assertFalse(witnesses([self.rows[0],unrelated],"demo"))

    def test_bad_indent_and_cycles_rejected(self):
        self.assertEqual(directed_paths(tree("entry","    └── demo"),"entry"),[])
        self.assertEqual(directed_paths(tree("entry","└── entry"),"entry"),[])
        self.assertEqual(directed_paths(tree("entry","└── demo\nnoise"),"entry"),[])

    def test_opaque_terminal_annotations_do_not_discard_unrelated_paths(self):
        raw=tree("entry","├── intermediate\n│   ├── demo\n│   └── shared  <-- (visited)\n└── other")
        self.assertEqual(directed_paths(raw,"entry"),[("entry","intermediate"),
            ("entry","intermediate","demo"),("entry","other")])
        self.assertFalse(witnesses([self.rows[0],receipt(2,"GetServiceDependencies",
            {"service_name":"entry"},tree("entry","└── demo  <-- (visited)"))],"demo"))

    def test_marked_descendants_and_inconsistent_tree_indent_rejected(self):
        for body in ("└── intermediate  <-- (visited)\n    └── demo",
                     "├── intermediate\n    └── demo\n└── other",
                     "└── intermediate\n└── demo"):
            self.assertEqual(directed_paths(tree("entry",body),"entry"),[])

    def test_no_positive_error_or_conflicting_topology(self):
        normal=receipt(1,"GetAlerts",{},'{"status":"normal","alert_count":0,"alerts":[]}')
        self.assertFalse(witnesses([normal,self.rows[1]],"demo"))
        second=receipt(3,"GetServiceDependencies",{"service_name":"entry"},tree("entry","└── different"))
        self.assertFalse(witnesses(self.rows+[second],"demo"))

    def test_unrelated_citation_and_changed_receipt_rejected(self):
        self.assertFalse(cites_witness(self.rows,"demo",[self.citations[0],{"ref":2,"role":"linkage","quote":"├── other"}]))
        self.assertFalse(cites_witness(self.rows,"demo",[{"ref":1,"role":"incident","quote":"entry"},self.citations[1]]))
        self.assertFalse(witnesses([self.rows[0],self.rows[1]|{"observation":"changed"}],"demo"))
