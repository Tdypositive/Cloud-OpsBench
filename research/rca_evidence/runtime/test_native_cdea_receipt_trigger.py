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

    def test_automatic_read_does_not_itself_trigger(self):
        self.add(-1,"identical")
        self.assertFalse(new_native_receipt(self.ledger,self.registry))


if __name__=="__main__":
    unittest.main()
