"""Service-only alias regressions using genuine native DescribeResource responses.

The native tool is instantiated with newly constructed in-memory caches, not
the benchmark. Mixed aliases preserve the original wire request and exact
receipt. These tests exercise the real CDEA planner, backend reporter and
conditional continuation. No model or historical record is opened.
"""
import importlib.util
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from pydantic import BaseModel

from asrs_workload import PORT, PROTOCOL
from cdea_backend_routes import backend_routes
from cdea_route_continuation import TRIGGER
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
import test_cdea_backend_routes as backend_fixture
import test_cdea_route_continuation as continuation_fixture
import test_cdea_route_inventory as inventory_fixture
import test_asrs_workload as workload_fixture

ROOT=Path(__file__).resolve().parents[3]
SPEC=importlib.util.spec_from_file_location("_service_alias_fixture_native_snapshot",ROOT/"agents/cloudops_skill_agent/tools/snapshot.py")
SNAP=importlib.util.module_from_spec(SPEC);SPEC.loader.exec_module(SNAP)
ALIASES=("services","service","svc","SVC","SERVICE","SeRvIcEs")
RAW="Name: app\nNamespace: demo\nSelector: app=app\nPort: grpc 80/TCP\nTargetPort: 8080/TCP\nEndpoints: 10.0.0.1:8080,10.0.0.2:8080\n"
NAMED="Name: app\nNamespace: demo\nType: ClusterIP\nSelector: app=app\nPort: api 80/TCP\nTargetPort: api/TCP\nEndpoints: <none>\n"

def native(kind,raw,name="app",namespace="demo"):
    tool=SNAP.KubernetesTools.__new__(SNAP.KubernetesTools)
    tool.default_namespace="demo"
    tool.tool_cache={tool._describe_resource_candidate_keys("services",name,namespace)[0]:raw}
    return tool.DescribeResource(kind,name,namespace)

def record(f,kind,raw,name="app",namespace="demo"):
    got=native(kind,raw,name,namespace)
    a=dict(resource_type=kind,name=name,namespace=namespace)
    ref=len(f.ledger.entries)+1
    f.ledger.append(NS(step_id=ref,action_name="DescribeResource",action_input=a,observation=got,error=None))
    assert f.ledger.entries[-1]["args"]==a and f.ledger.raw(ref)==got
    if kind in ALIASES:assert got==raw
    return ref

class AppYaml(BaseModel):
    app_name:str

class ServiceAliasReceiptRoutes(unittest.TestCase):
    def test_named_service_candidate_and_template_offer_from_all_legal_aliases(self):
        for kind in ALIASES:
            with self.subTest(kind=kind):
                f=inventory_fixture.CDEARouteInventoryTests().fixture(pods=0,owners=False)
                ref=record(f,kind,NAMED)
                e=NativeCDEA(f.ledger,NS(remaining=100),{"GetAppYAML":NS(args_schema=AppYaml)},None,{})
                plan,_=e._plan()
                [read]=[x for x in plan[1] if x.tool=="GetAppYAML"]
                self.assertEqual(read.arguments,{"app_name":"app"})
                self.assertIn(ref,read.evidence_refs)
                [c]=[c for c,i in f.ledger.evaluated if c.identity==PORT+"@app/app"]
                self.assertEqual(c.conditions,dict.fromkeys("BMLX","unknown"))
                self.assertFalse(read.condition_groups or read.decision_groups or read.competition_groups)

    def test_named_service_does_not_use_invalid_scope_selector_or_conflicting_aliases(self):
        for kind,raw,name,ns in (
            ("svc ",NAMED,"app","demo"),
            ("SVC",NAMED,"app","other"),
            ("SVC",NAMED,"not-app","demo"),
            ("SVC",NAMED.replace("Selector: app=app","Selector: app=other"),"app","demo")):
            with self.subTest(kind=kind,raw=raw,name=name,ns=ns):
                f=inventory_fixture.CDEARouteInventoryTests().fixture(pods=0,owners=False)
                record(f,kind,raw,name,ns)
                plan,_=NativeCDEA(f.ledger,NS(remaining=100),{"GetAppYAML":NS(args_schema=AppYaml)},None,{})._plan()
                self.assertFalse(plan and any(x.tool=="GetAppYAML" for x in plan[1]))
        for first,second in (("services","SVC"),("SVC","services")):
            f=inventory_fixture.CDEARouteInventoryTests().fixture(pods=0,owners=False)
            record(f,first,NAMED);record(f,second,NAMED.replace("TargetPort: api/TCP","TargetPort: alternate/TCP"))
            plan,_=NativeCDEA(f.ledger,NS(remaining=100),{"GetAppYAML":NS(args_schema=AppYaml)},None,{})._plan()
            self.assertFalse(plan and any(x.tool=="GetAppYAML" for x in plan[1]))

    def test_backend_projection_and_exact_alias_duplicate(self):
        for kind in ALIASES:
            with self.subTest(kind=kind):
                f=backend_fixture.BackendRouteTests().fixture()
                ref=record(f,kind,RAW)
                routes=backend_routes(f.ledger)
                self.assertEqual(set(routes),{"app/app"})
                row=routes["app/app"]
                self.assertEqual((row["service_ref"],row["matched_endpoint_count"]),(ref,2))
                for key,val in (("request_execution","unverified"),("listener_inventory","unverified"),("global_exclusion","not_inferred")):
                    self.assertEqual(row[key],val)
                record(f,"SVC" if kind!="SVC" else "service",RAW)
                self.assertEqual(backend_routes(f.ledger),routes)
                # Do not interpret foreign observations as a conflict in demo.
                record(f,"SVC",RAW.replace("Namespace: demo","Namespace: elsewhere"),namespace="elsewhere")
                self.assertEqual(backend_routes(f.ledger),routes)
    def test_backend_projection_conflicting_service_views_remove_route(self):
        for a,b in (("services","svc"),("SVC","services"),("services","SVC"),("SeRvIcEs","SERVICE")):
            with self.subTest(a=a,b=b):
                f=backend_fixture.BackendRouteTests().fixture()
                record(f,a,RAW)
                self.assertEqual(backend_routes(f.ledger)["app/app"]["matched_endpoint_count"],2)
                record(f,b,RAW.replace("10.0.0.2:8080","10.0.0.9:8080"))
                self.assertEqual(backend_routes(f.ledger),{})
        f=backend_fixture.BackendRouteTests().fixture();record(f,"svc ",RAW)
        self.assertEqual(backend_routes(f.ledger),{})

    def continuation(self,kind,*,duplicate=False,**scenario):
        # Keep the test's actual NativeCDEA engine and registered Describe tool.
        # Supply only the initial, real native Describe response under this spelling.
        def service(f,*,selector="app=app",port=8080,proto="TCP",endpoint="10.0.0.1:8080"):
            raw=f"Name: app\nNamespace: demo\nSelector: {selector}\nPort: grpc 80/{proto}\nTargetPort: {port}/{proto}\nEndpoints: {endpoint}\n"
            record(f,kind,raw)
            if duplicate:record(f,"service" if kind!="service" else "SVC",raw)
        with patch.object(workload_fixture.WorkloadTest,"service",service):
            return continuation_fixture.RouteContinuationTest().incident(**scenario)

    def test_conditional_route_continuation_all_aliases(self):
        for kind in ALIASES:
            with self.subTest(kind=kind):
                f,e,seen=self.continuation(kind)
                self.assertEqual(seen,[("deployments","app"),("pods","app-rs-p"),("replicasets","app-rs")])
                row=f.ledger.state["V"][PROTOCOL+"@app/app"]
                self.assertEqual({k:row[k] for k in "BML"},dict.fromkeys("BML","supported"))
                self.assertNotEqual(row["X"],"supported")
                self.assertEqual(len([r for r in e.records if r.get("trigger")==TRIGGER]),2)

    def test_conditional_route_continuation_mixedcase_controls_keep_original_checks(self):
        for kind in ("services","SVC","SeRvIcEs"):
            for scenario in (dict(duplicate=True),dict(endpoint=""),dict(endpoint="10.0.0.1:8080,10.0.0.2:8080"),
                             dict(proto="TCP"),dict(dep="Name: app\nNamespace: foreign\n")):
                with self.subTest(kind=kind,scenario=scenario):
                    f,e,seen=self.continuation(kind,**scenario)
                    self.assertFalse(any(r.get("trigger")==TRIGGER for r in e.records))
                    self.assertLessEqual(len(seen),1)
        f,e,seen=self.continuation("svc ")
        self.assertFalse(any(r.get("trigger")==TRIGGER for r in e.records))
        self.assertFalse(seen)

if __name__=="__main__":unittest.main()
