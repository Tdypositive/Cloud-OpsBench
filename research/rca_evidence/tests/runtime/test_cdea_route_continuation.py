"""Native-advisor tests for strict, receipt-bound conditional route discovery."""
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from asrs_workload import PROTOCOL, PORT, service_conditions
from cdea_online_state import OnlineLedger
from cdea_route_continuation import TRIGGER, contrast, readmit
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
import test_asrs_workload as fixtures
from test_cdea_placement_continuation import Describe, step


WIDE="""NAME READY STATUS RESTARTS AGE IP NODE
app-rs-p 1/1 Running 0 50s 10.0.0.1 host
"""
DEP="""Name: app
Namespace: demo
Pod Template:
  Labels: app=app
  Containers:
    main:
    Port: 8080/TCP
    Readiness: grpc <pod>:8080  delay=5s
NewReplicaSet: app-rs (1/1 replicas created)
"""
RS="""Name: app-rs
Namespace: demo
Controlled By: Deployment/app
"""


class RouteContinuationTest(unittest.TestCase):
    def incident(self,*,wide=WIDE,dep=DEP,proto="UDP",port=8080,endpoint="10.0.0.1:8080",
                 pod=None,rs=RS,registry=True,calls=6):
        f=fixtures.WorkloadTest()
        f.setUp()
        f.ledger=OnlineLedger("demo")
        f.ledger.append(step(1,"GetResources",dict(namespace="demo",resource_type="pods",output_wide=True),wide))
        f.service(proto=proto,port=port,endpoint=endpoint)
        seen=[]
        returned={"deployments":dep,"pods":f.running if pod is None else pod,"replicasets":rs}
        def execute(tool,args):
            self.assertEqual(tool,"DescribeResource")
            seen.append((args["resource_type"],args["name"]))
            raw=returned[args["resource_type"]]
            return dict(error=None if raw else "absent",observation=raw)
        def append(ledger,tool,args,value,error):
            ledger.append(step(-len(seen),tool,args,value,error))
        registered={"DescribeResource":NS(args_schema=Describe)} if registry else {}
        engine=NativeCDEA(f.ledger,ChargedNativeTools(NS(execute=execute),calls),registered,None,{})
        with patch.dict(sys.modules,{"shared_gap_loop":NS(append_observation=append)}):
            engine.advance(6)
            engine.advance(6)
        return f,engine,seen

    def test_only_real_scoped_returns_reach_verified_local_predicate(self):
        f,engine,seen=self.incident()
        self.assertEqual(seen,[("deployments","app"),("pods","app-rs-p"),("replicasets","app-rs")])
        a,b=[r for r in engine.records if r.get("trigger")==TRIGGER]
        self.assertEqual([a["prerequisite_receipt"],b["prerequisite_receipt"]],[-1,-2])
        self.assertEqual(set(a["selected_basis"]["basis_refs"]),{1,2,-1})
        self.assertEqual(set(b["selected_basis"]["basis_refs"]),{1,2,-1,-2})
        changes=[{x["condition"] for x in row["effect"]["attributed"]} for row in f.ledger.actions]
        self.assertFalse(any(set("ML") & c for c in changes[:-1]))
        self.assertTrue(set("ML")<=changes[-1])
        result=f.ledger.state["V"][PROTOCOL+"@app/app"]
        self.assertEqual([result[k] for k in "BML"],["supported"]*3)
        self.assertNotEqual(result["X"],"supported")
        f.ledger.project(engine,2,set())
        self.assertIn('"verified_local_route_comparison":', f.ledger.frames[-1]["projection"])

    def test_port_only_difference_cannot_manufacture_request_linkage(self):
        f,_,seen=self.incident(proto="TCP",port=8081,endpoint="10.0.0.1:8081")
        self.assertEqual(len(seen),3)
        result=f.ledger.state["V"][PORT+"@app/app"]
        self.assertEqual(result["M"],"supported")
        self.assertEqual(result["L"],"unknown")

    def test_require_unique_endpoint_active_wide_and_same_namespace(self):
        for args in (dict(proto="TCP"),dict(endpoint=""),dict(endpoint="10.0.0.1:8080,10.0.0.2:8080"),
                     dict(endpoint="10.0.0.1:8080,10.0.0.1:8080"),dict(endpoint="10.0.0.1:8081"),
                     dict(dep=DEP.replace("demo","other")),dict(dep=DEP.replace("8080/TCP","other")),
                     dict(dep=DEP.replace("1/1","2/2")),dict(dep=DEP.replace("app=app","app=other")),
                     dict(wide=WIDE.replace("0.1 host","0.1")),dict(wide=WIDE.replace("1/1","0/1")),
                     dict(wide=WIDE+"other 1/1 Running 0 50s 10.0.0.1 there\n"),
                     dict(wide=WIDE+"app-rs-q 1/1 Running 0 50s 10.0.0.2 there\n")):
            with self.subTest(args=args):
                f,engine,seen=self.incident(**args)
                self.assertEqual(seen,[("deployments","app")])
                self.assertFalse(any(row.get("trigger")==TRIGGER for row in engine.records))
        self.assertFalse(self.incident(registry=False)[2])

    def test_no_optimistic_chain_and_no_global_exclusion(self):
        fx=fixtures.WorkloadTest()
        fx.setUp()
        for raw in ("",fx.running.replace("10.0.0.1","10.0.0.9"),
                    fx.running.replace("ReplicaSet/app-rs","ReplicaSet/other"),
                    fx.running.replace("Ready True","Ready False"),fx.running.replace("demo","other"),
                    fx.running.replace("app=app","app=different")):
            f,_,seen=self.incident(pod=raw)
            self.assertEqual(len(seen),2)
            candidate,_=service_conditions(f.ledger,dict(root_cause=PROTOCOL,fault_object="app/app"))
            self.assertEqual(candidate.conditions["L"],"unknown")
            self.assertFalse(any(c["condition"]=="L" and c["after"]=="supported"
                                 for a in f.ledger.actions for c in a["effect"]["attributed"]))
        f,_,seen=self.incident(rs=RS.replace("Deployment/app","Deployment/other"))
        self.assertEqual(len(seen),3)
        candidate,_=service_conditions(f.ledger,dict(root_cause=PROTOCOL,fault_object="app/app"))
        self.assertEqual(candidate.conditions["M"],"unknown")
        self.assertFalse(any(c["condition"]=="M" and c["after"]=="supported"
                             for a in f.ledger.actions for c in a["effect"]["attributed"]))

    def test_recheck_before_dispatch_or_yield_to_other_action(self):
        f,engine,seen=self.incident(calls=1)
        self.assertEqual(len(seen),1)
        self.assertEqual(engine.records[-1]["status"],"execution_limit")
        first=engine.records[0]["read"]
        route=contrast(f.ledger,first)
        plan,_=engine._plan()
        self.assertIsNotNone(readmit(engine,plan,route,"pods",route.refs))
        self.assertIsNone(readmit(engine,(plan[0],plan[1]*2,plan[2]),route,"pods",route.refs))
        self.assertIsNone(readmit(engine,plan,route,"replicasets",route.refs))
        engine.registry.clear()
        self.assertIsNone(readmit(engine,plan,route,"pods",route.refs))
