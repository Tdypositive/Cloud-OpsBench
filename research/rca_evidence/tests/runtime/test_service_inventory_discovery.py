"""Scope-bound Service inventory discovery never establishes backend binding."""
import unittest
from types import SimpleNamespace
from pydantic import BaseModel
from evidence_ledger import EvidenceLedger
from asrs_workload import service_conditions,service_inventory_refs
from cdea_actions import select_check


class DescribeArgs(BaseModel):
    namespace:str
    resource_type:str
    name:str


def append(ledger,ref,raw,*,kind="services",namespace="boutique",name=None,error=None):
    ledger.append(SimpleNamespace(step_id=ref,action_name="GetResources",action_input={
        "resource_type":kind,"namespace":namespace,"name":name},
        observation=raw,error=error))


TABLE="NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\nexample ClusterIP 10.0.0.1 <none> 80/TCP 1d\nother ClusterIP 10.0.0.2 <none> 80/TCP 1d"


class ServiceInventoryTests(unittest.TestCase):
    def test_inventory_anchor_offers_read_not_binding(self):
        for alias in ("services","service","svc"):
            ledger=EvidenceLedger("boutique")
            append(ledger,1,TABLE,kind=alias)
            c,info=service_conditions(ledger,{"root_cause":"service_selector_mismatch","fault_object":"app/example"})
            self.assertEqual(service_inventory_refs(ledger,"example"),[1])
            self.assertTrue(all(v=="unknown" for v in c.conditions.values()))
            offer=info["graded_binding_next_checks"][0]
            self.assertEqual(offer["basis"],1)
            self.assertEqual(offer["arguments"],{"resource_type":"deployments","namespace":"boutique","name":"example"})
            registry={"DescribeResource":SimpleNamespace(args_schema=DescribeArgs)}
            _,allowed=select_check([offer],ledger,registry)
            self.assertEqual(len(allowed),1)

    def test_no_name_guess_scope_mismatch_or_malformed_table(self):
        for raw,kw in ((TABLE,{"namespace":"other"}),(TABLE,{"kind":"pods"}),
                       (TABLE,{"name":"other"}),(TABLE,{"error":"failed"}),
                       ("example ClusterIP 10.0.0.1 <none> 80/TCP 1d",{}),
                       (TABLE+"\nexample ClusterIP 10.0.0.3 <none> 80/TCP 1d",{})):
            ledger=EvidenceLedger("boutique")
            append(ledger,1,raw,**kw)
            self.assertFalse(service_inventory_refs(ledger,"example"))
        ledger=EvidenceLedger("boutique")
        append(ledger,1,TABLE)
        self.assertFalse(service_inventory_refs(ledger,"exam"))

    def test_inventory_does_not_create_positive_rival_or_local_condition(self):
        ledger=EvidenceLedger("boutique")
        append(ledger,1,TABLE)
        for cause in ("service_selector_mismatch","service_protocol_mismatch","service_port_mapping_mismatch"):
            c,info=service_conditions(ledger,{"root_cause":cause,"fault_object":"app/example"})
            self.assertEqual(c.conditions,dict.fromkeys("BMLX","unknown"))
            self.assertEqual(info["graded_binding_obligations"],["B"])


if __name__=="__main__":
    unittest.main()
