import json
import unittest
from inventory_source_audit import inventory_status, captured_plain, raw_plain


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

    def test_quota_singular_alias_is_a_recorded_inventory(self):
        table = "NAME AGE REQUEST LIMIT\nquota 3s pods:0/1 <none>"
        key = 'GetResources:'+json.dumps({'resource_type':'resourcequota','namespace':'demo','name':''})
        self.assertEqual(captured_plain({key:table},'resourcequotas','demo'),'populated_table')
        self.assertEqual(raw_plain({'kubectl get resourcequota -n demo':table},'resourcequotas','demo'),'populated_table')

    def test_alias_conflict_and_scope_remain_distinct(self):
        table = "NAME AGE\nquota 3s"
        def key(kind, namespace='demo', **extra):
            return 'GetResources:'+json.dumps({'resource_type':kind,'namespace':namespace,**extra})
        cache = {key('resourcequota','other'):table,key('resourcequota',name='quota'):table}
        self.assertEqual(captured_plain(cache,'resourcequotas','demo'),'not_captured')
        cache.update({key('resourcequota'):table,key('resourcequotas'):''})
        self.assertEqual(captured_plain(cache,'resourcequotas','demo'),'conflicting_capture')
        raw = {'kubectl get resourcequota -n demo':table,'kubectl get resourcequotas -n demo':''}
        self.assertEqual(raw_plain(raw,'resourcequotas','demo'),'conflicting_capture')
        self.assertEqual(raw_plain({'kubectl get resourcequota -n other':table},'resourcequotas','demo'),'not_captured')
