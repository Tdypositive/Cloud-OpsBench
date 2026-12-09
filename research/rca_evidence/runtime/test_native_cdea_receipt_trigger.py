"""New automatic acquisition requires a genuinely new native receipt."""
from types import SimpleNamespace
import unittest
from pydantic import BaseModel
from native_cdea_acquisition import new_native_receipt


class Args(BaseModel):
    resource_type:str
    name:str
    namespace:str


class TriggerTest(unittest.TestCase):
    def setUp(self):
        self.registry={"DescribeResource":SimpleNamespace(args_schema=Args)}
        self.ledger=SimpleNamespace(namespace="boutique",entries=[])

    def add(self,ref,digest,*,resource_type="pods",name="app",status="observed",error=None):
        self.ledger.entries.append({"step":ref,"tool":"DescribeResource","args":{
            "resource_type":resource_type,"name":name,"namespace":"boutique"},
            "status":status,"error":error,"observation_sha256":digest})

    def test_duplicate_of_automatic_receipt_is_not_new(self):
        self.add(-1,"identical")
        self.add(1,"identical",resource_type="pod")
        self.assertFalse(new_native_receipt(self.ledger,self.registry))
        self.add(2,"changed",resource_type="pod")
        self.assertTrue(new_native_receipt(self.ledger,self.registry))

    def test_distinct_scope_remains_new(self):
        self.add(-1,"identical")
        self.add(1,"identical",name="other")
        self.assertTrue(new_native_receipt(self.ledger,self.registry))

    def test_unobserved_receipt_does_not_preempt_valid_read(self):
        self.add(-1,"identical",status="unknown")
        self.add(1,"identical")
        self.assertTrue(new_native_receipt(self.ledger,self.registry))
        self.add(2,"changed",error="failed")
        self.assertFalse(new_native_receipt(self.ledger,self.registry))

    def test_schema_alias_cannot_reset_stall_or_recovery_identity(self):
        from native_cdea_acquisition import cdea_evidence_version
        from native_progress import NativeProgress
        self.add(1,"same",resource_type="pods")
        version=cdea_evidence_version(self.ledger,self.registry)
        state=SimpleNamespace(history=[])
        progress=NativeProgress()
        self.assertIsNone(progress.update(state,self.ledger,self.registry))
        for i in range(2,10):
            self.add(i,"same",resource_type="pod" if i%2 else "pods")
            state.history.append(SimpleNamespace(action_type="tool",action_name="DescribeResource",
                action_input=self.ledger.entries[-1]["args"],error=None))
            self.assertEqual(cdea_evidence_version(self.ledger,self.registry),version)
            reason=progress.update(state,self.ledger,self.registry)
        self.assertEqual(reason,"extended_investigation_without_new_evidence")
        self.add(10,"changed",resource_type="pod")
        self.assertNotEqual(cdea_evidence_version(self.ledger,self.registry),version)
        self.assertIsNone(progress.update(state,self.ledger,self.registry))

    def test_automatic_read_does_not_itself_trigger(self):
        self.add(-1,"identical")
        self.assertFalse(new_native_receipt(self.ledger,self.registry))


if __name__=="__main__":
    unittest.main()
