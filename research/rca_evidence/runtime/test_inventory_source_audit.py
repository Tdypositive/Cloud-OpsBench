import json
import unittest
from inventory_source_audit import inventory_status, captured_plain


class InventorySourceAuditTests(unittest.TestCase):
    def test_missing_blank_and_header_distinguished(self):
        self.assertEqual(inventory_status(None),"null_capture")
        self.assertEqual(inventory_status(""),"blank_capture")
        self.assertEqual(inventory_status("NAME TYPE DATA AGE"),"header_only")
        self.assertEqual(captured_plain({},"secrets","demo"),"not_captured")

    def test_fallback_never_certifies_absence(self):
        for text in ("No resources found in demo namespace.","No secrets found.",
                     "Error from server (NotFound): secrets \"example\" not found"):
            self.assertNotEqual(inventory_status(text),"populated_table")

    def test_positive_table_only(self):
        self.assertEqual(inventory_status("NAME TYPE DATA AGE\nexample Opaque 1 3s"),"populated_table")
        self.assertEqual(inventory_status("NAME TYPE DATA AGE\nexample Opaque"),"malformed_table")

    def test_scoped_plain_inventory_only(self):
        def key(**extra):
            return "GetResources:"+json.dumps({"resource_type":"secrets","namespace":"demo",**extra})
        cache={key(name="example"):"NAME TYPE DATA AGE\nexample Opaque 1 3s",
               key(output_yaml=True):"secret data",
               key(show_labels=True):"NAME TYPE DATA AGE LABELS\nexample Opaque 1 3s a=b"}
        self.assertEqual(captured_plain(cache,"secrets","demo"),"not_captured")
        cache[key(name="")]=""
        self.assertEqual(captured_plain(cache,"secrets","demo"),"blank_capture")
        cache[key(name=None)]="NAME TYPE DATA AGE\nexample Opaque 1 3s"
        self.assertEqual(captured_plain(cache,"secrets","demo"),"conflicting_capture")
