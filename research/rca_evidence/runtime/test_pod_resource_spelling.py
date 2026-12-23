"""Pod spelling is not independent evidence, a scope change, or a finding."""
import itertools
import unittest
from types import SimpleNamespace as NS
from pydantic import BaseModel
from evidence_ledger import EvidenceLedger
from cdea_actions import validated_arguments
from native_cdea_acquisition import observed_identity, new_native_receipt
from observation_helpers import action_key, resource_type

class DescribeArgs(BaseModel):
    resource_type: str
    namespace: str
    name: str

class PodSpellingTest(unittest.TestCase):
    REG={"DescribeResource":NS(args_schema=DescribeArgs)}

    def append(self, ledger, spelling, *, ns="demo", name="api-aa", change="", err=None):
        args={"namespace":ns,"name":name,"resource_type":spelling}
        raw=("Name:  "+name+"\nNamespace:  "+ns+
             "\nLabels:  app=api\nStatus:  Pending\nControlled By:  ReplicaSet/api-r\n"+change)
        ledger.append(NS(step_id=len(ledger.entries)+1,action_name="DescribeResource",action_input=args,
                         observation=raw,error=err))
        self.assertEqual(ledger.entries[-1]["args"],args)
        return ledger.entries[-1]

    def test_all_native_pod_spellings_only(self):
        for word in ("po","pod","pods"):
            for chars in itertools.product(*((c.lower(),c.upper()) for c in word)):
                spelling="".join(chars)
                self.assertEqual(resource_type({"resource_type":spelling}),"pods")
                args={"namespace":"demo","name":"api-aa","resource_type":spelling}
                self.assertEqual(validated_arguments("DescribeResource",args,self.REG,"demo"),
                                 {**args,"resource_type":"pods"})
        for unsupported in ("pod "," po","pod/aa","p","podz","","svc","NO","NODES"):
            self.assertEqual(resource_type({"resource_type":unsupported}),unsupported)
        self.assertIsNone(resource_type({"resource_type":None}))
        self.assertEqual(resource_type({"resource_type":"rs"}),"replicasets")

    def test_equal_observed_bytes_and_scope_one_identity_two_receipts(self):
        l=EvidenceLedger("demo")
        a=self.append(l,"pOd");b=self.append(l,"PO")
        self.assertEqual(len(l.entries),2)
        self.assertEqual([e["args"]["resource_type"] for e in l.entries],["pOd","PO"])
        self.assertEqual([r for r,_ in l.facts("pod")],[1,2])
        self.assertEqual(a["facts"],b["facts"])
        self.assertEqual(a["observation_sha256"],b["observation_sha256"])
        self.assertEqual(observed_identity(a,self.REG,"demo"),observed_identity(b,self.REG,"demo"))
        self.assertFalse(new_native_receipt(l,self.REG))

    def test_changed_bytes_or_target_is_fresh_wrong_namespace_not_bound(self):
        l=EvidenceLedger("demo");a=self.append(l,"pods");b=self.append(l,"po",change="New observed line\n")
        self.assertTrue(new_native_receipt(l,self.REG))
        self.assertNotEqual(observed_identity(a,self.REG,"demo"),observed_identity(b,self.REG,"demo"))
        self.append(l,"po",name="api-bb");self.assertTrue(new_native_receipt(l,self.REG))
        c=self.append(l,"po",ns="other")
        self.assertNotEqual(action_key("DescribeResource",a["args"]),action_key("DescribeResource",c["args"]))
        self.assertIsNone(observed_identity(c,self.REG,"demo"));self.assertNotIn("pod",c["facts"])
        self.assertNotIn("pod",self.append(l,"pod ")["facts"])
        fault=self.append(l,"po",err="tool failed")
        self.assertIsNone(observed_identity(fault,self.REG,"demo"));self.assertNotIn("pod",fault["facts"])
if __name__=="__main__":
    unittest.main()
