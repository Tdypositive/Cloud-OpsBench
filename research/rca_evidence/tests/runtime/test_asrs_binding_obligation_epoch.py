from copy import deepcopy
import json
import unittest
from types import SimpleNamespace

from pydantic import BaseModel
from asrs_binding_obligation_epoch import binding_epoch
from asrs_code_defect import code_conditions
from evidence_ledger import EvidenceLedger
from native_stop_recovery import evidence_version,reachability
from test_asrs_code_defect import add,listing,manifest


class ManifestArgs(BaseModel):
    app_name:str


class DescribeArgs(BaseModel):
    namespace:str
    resource_type:str
    name:str


class ScopedIdentityEpochTest(unittest.TestCase):
    def setUp(self):
        self.ledger=EvidenceLedger("boutique")
        add(self.ledger,"ListCodeFiles",{"app_name":"demo"},listing())
        self.registry={"GetAppYAML":SimpleNamespace(args_schema=ManifestArgs),
                       "DescribeResource":SimpleNamespace(args_schema=DescribeArgs)}
        self.proposal={"root_cause":"code_busy_loop","fault_object":"app/demo"}
        self.gate=dict(decision="abstain",terminal_status="stalled")

    def key(self,ledger=None,proposal=None,registry=None,extra_group=False):
        ledger=self.ledger if ledger is None else ledger
        proposal=self.proposal if proposal is None else proposal
        registry=self.registry if registry is None else registry
        c,i=code_conditions(ledger,proposal,observable=True)
        evaluated=[(c,i)]
        r=reachability(evaluated,c.identity,ledger,registry,self.gate)
        if extra_group:
            r=dict(r,groups=r["groups"]+[dict(kind="incident_dependency_input",state="reachable")])
        return binding_epoch(ledger,evaluated,c.identity,registry,r)

    def test_unrelated_success_cannot_renew_same_actionable_identity(self):
        key=self.key()
        self.assertIsNotNone(key)
        old=evidence_version(self.ledger)
        add(self.ledger,"GetAppYAML",{"app_name":"another"},manifest("another"))
        self.assertNotEqual(evidence_version(self.ledger),old)
        self.assertEqual(self.key(),key)

    def test_real_local_effect_refreshes_epoch_without_causal_credit(self):
        old=self.key()
        add(self.ledger,"GetErrorLogs",{"namespace":"boutique","service_name":"demo"},
            json.dumps(dict(total_log_count=2,total_errors=1,patterns=[dict(count=1,sample="same-service anomaly")])))
        self.assertIsNotNone(self.key())
        self.assertNotEqual(self.key(),old)
        cand,_=code_conditions(self.ledger,self.proposal,observable=True)
        self.assertEqual(dict(cand.conditions),dict(B="unknown",M="unknown",L="unknown",X="unknown"))

    def test_distinct_candidate_same_b_gap_does_not_change_material_scope(self):
        self.assertIsNotNone(self.key())
        self.assertEqual(self.key(proposal={"root_cause":"code_wrong_return","fault_object":"app/demo"}),self.key())

    def test_another_admissible_route_or_genuine_binding_changes_obligations(self):
        restricted={"GetAppYAML":self.registry["GetAppYAML"]}
        self.assertIsNotNone(self.key(registry=restricted))
        self.assertNotEqual(self.key(),self.key(registry=restricted))
        self.assertIsNone(self.key(extra_group=True))
        add(self.ledger,"GetAppYAML",{"app_name":"demo"},manifest())
        self.assertIsNone(self.key())

if __name__=="__main__":
    unittest.main()
