"""End-to-end, no-model endpoint discovery through the native CDEA planner."""
import json
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from cdea_online_state import MARKER, OnlineLedger
from cdea_endpoint_discovery import endpoint_discovery_plan
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
import test_asrs_workload as workload
from test_cdea_placement_continuation import Describe, step

HEADER="NAME READY STATUS RESTARTS AGE IP NODE NOMINATED NODE READINESS GATES\n"
ROWS=("app-rs-p 1/1 Running 0 10m 10.0.0.1 node-a <none> <none>\n"
      "app-rs-q 1/1 Running 1 (8m ago) 10m 10.0.0.2 node-b <none> <none>\n")


class CDEAEndpointDiscoveryTests(unittest.TestCase):
    registry={"DescribeResource":NS(args_schema=Describe)}

    def fixture(self, rows=ROWS, namespace="demo", *, cross=False, output_wide=True):
        f=workload.WorkloadTest()
        f.setUp()
        f.ledger=OnlineLedger("demo")
        f.append("pods",f.name,f.running)
        f.owners()
        self.inventory(f,rows,namespace,output_wide=output_wide)
        if cross:
            self.inventory(f,ROWS.replace("10.0.0.2","10.0.0.3"),namespace)
        f.service(endpoint="10.0.0.1:8080,10.0.0.2:8080")
        return f

    def inventory(self,f,rows,ns,output_wide=True):
        f.ledger.append(step(len(f.ledger.entries)+1,"GetResources",
                     dict(namespace=ns,resource_type="pods",output_wide=output_wide),HEADER+rows))

    def test_native_dispatch_reads_exact_pod_and_updates_backend_mapping(self):
        for correct_ip,mixed in ((True,False),(True,True),(False,False)):
            with self.subTest(correct_ip=correct_ip,mixed=mixed):
                f=self.fixture()
                target="10.0.0.2" if correct_ip else "10.0.0.3"
                raw=f.running.replace("app-rs-p","app-rs-q").replace("10.0.0.1",target)
                if mixed:
                    raw=raw.replace("8080","9090")
                attempts=[]
                def execute(tool,args):
                    attempts.append((tool,args))
                    return dict(observation=raw,error=None)
                def append(ledger,tool,args,raw,error):
                    ledger.append(step(-len(ledger.entries),tool,args,raw,error))
                e=NativeCDEA(f.ledger,ChargedNativeTools(NS(execute=execute),4),self.registry,None,{})
                plan,_=e._plan()
                c,=plan[1]
                self.assertEqual(c.role,"endpoint_backend_discovery")
                self.assertEqual(c.evidence_refs,(4,5))
                self.assertFalse(c.candidate_groups or c.condition_groups)
                with patch.dict(sys.modules,{"shared_gap_loop":NS(append_observation=append)}):
                    e.advance(5)
                    e.advance(5)
                self.assertEqual(attempts,[("DescribeResource",
                    dict(namespace="demo",resource_type="pods",name="app-rs-q"))])
                packet=json.JSONDecoder().raw_decode(f.ledger.project(e,5,set()).split(MARKER,1)[1])[0]
                detailed,=packet["captured_backend_routes"]["changed"]
                self.assertEqual(detailed["matched_endpoint_count"],2 if correct_ip else 1)
                self.assertEqual(detailed["request_execution"],"unverified")
                effect,=[r["endpoint_read_effect"] for r in e.records if "endpoint_read_effect" in r]
                self.assertEqual(effect["status"],"new_replica_local_contrast" if mixed else
                                 "mapping_only" if correct_ip else "no_new_backend_binding")
                self.assertEqual(effect["request_linkage"],"unverified")
                self.assertEqual(effect["new_local_predicates"],["target_port_vs_ready_probe"] if mixed else [])
                if mixed:
                    row,=detailed["predicate_distinctions"]
                    self.assertEqual(row["matching"],["app-rs-p"])
                    self.assertEqual(row["different"],["app-rs-q"])
                    self.assertIn(effect["receipt_ref"],row["refs"])
                else:
                    self.assertEqual(detailed["predicate_distinctions"],[])
                self.assertIsNone(endpoint_discovery_plan(f.ledger,self.registry))

    def test_duplicate_ip_foreign_scope_malformed_or_conflicting_inventory_deny_followup(self):
        for kwargs in ({"namespace":"foreign"},
                       {"cross":True},
                       {"rows":ROWS+"other 1/1 Running 0 10m 10.0.0.2 node-b <none> <none>\n"},
                       {"rows":ROWS.replace("10.0.0.2","10.0.0.3")},
                       {"rows":ROWS+"... output truncated\n"}):
            with self.subTest(kwargs=kwargs):
                f=self.fixture(**kwargs)
                self.assertIsNone(endpoint_discovery_plan(f.ledger,self.registry))
        self.assertIsNone(endpoint_discovery_plan(self.fixture().ledger,{}))

    def test_existing_failed_pod_read_is_not_retried(self):
        f=self.fixture()
        f.ledger.append(step(6,"DescribeResource",dict(namespace="demo",resource_type="pods",
                             name="app-rs-q"),None,"not observed"))
        self.assertIsNone(endpoint_discovery_plan(f.ledger,self.registry))
