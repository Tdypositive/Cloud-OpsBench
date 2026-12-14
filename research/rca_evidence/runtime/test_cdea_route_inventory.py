"""CDEA admission from real scoped observations, never answer labels."""
from types import SimpleNamespace as NS
import sys
import unittest
from unittest.mock import patch

from asrs_snapshot import evaluate_snapshot_candidates
from asrs_workload import SERVICE_CAUSES, SELECTOR, PORT
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
import test_asrs_workload as workload
from native_treatment import ChargedNativeTools
from test_cdea_placement_continuation import Describe, step


HEADER = "NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE\n"
SERVICE = "app ClusterIP 10.0.0.10 <none> 80/TCP 1m\n"


class CDEARouteInventoryTests(unittest.TestCase):
    def fixture(self, *, owners=True, pods=1, ledger_type=OnlineLedger):
        f = workload.WorkloadTest()
        f.setUp()
        f.ledger = ledger_type("demo")
        if pods:
            f.append("pods", f.name, f.running)
        if pods == 2:
            f.append("pods", "app-rs-q", f.running.replace("app-rs-p", "app-rs-q"))
        if owners:
            f.owners()
        return f

    def inventory(self, f, body=SERVICE, namespace="demo", error=None):
        f.ledger.append(NS(step_id=len(f.ledger.entries)+1, action_name="GetResources",
            action_input={"resource_type":"services","namespace":namespace},
            observation=HEADER+body, error=error))

    def route_rows(self, f):
        return [(c,info) for c,info in f.ledger.evaluated
                if c.identity.split("@")[0] in SERVICE_CAUSES]

    def checks(self, f, registered=True):
        registry = {"DescribeResource": NS(args_schema=Describe)} if registered else {}
        plan, _ = NativeCDEA(f.ledger, NS(remaining=100), registry, None, {})._plan()
        return [a for a in plan[1] if a.tool=="DescribeResource" and
                a.arguments["resource_type"]=="services"] if plan else []

    def test_path_enters_real_cdea_planner_only_then_read_can_validate(self):
        f = self.fixture()
        self.assertFalse(self.route_rows(f))
        self.assertFalse(self.checks(f))
        self.inventory(f)
        rows = self.route_rows(f)
        self.assertEqual(len(rows), len(SERVICE_CAUSES))
        self.assertTrue(all(all(v=="unknown" for v in c.conditions.values()) for c,_ in rows))
        self.assertFalse(f.ledger.state["candidate_sets"]["sets"])
        self.assertFalse(self.checks(f, registered=False))
        row, = self.checks(f)
        self.assertEqual(row.arguments, {"namespace":"demo","resource_type":"services","name":"app"})
        self.assertEqual({axis for _,_,axis in row.condition_groups}, set("BML"))
        self.assertFalse(evaluate_snapshot_candidates(f.ledger, [], None, {}, observable=True),
                         "ASRS/default proposal generation stays unchanged")
        f.service(selector="other=app", endpoint="")
        c, _ = next((c,i) for c,i in self.route_rows(f) if c.identity.startswith(SELECTOR+"@"))
        self.assertEqual([c.conditions[k] for k in "BML"], ["supported"]*3)
        self.assertFalse(self.checks(f))  # do not reread the admitted action

    def test_recovery_reads_service_once_and_depends_on_returned_receipt(self):
        reason = "extended_investigation_without_new_evidence"
        for error in (None, "snapshot unavailable"):
            with self.subTest(error=error):
                f = self.fixture()
                self.inventory(f)
                calls = []
                raw = ("Name: app\nNamespace: demo\nSelector: other=app\n"
                       "Port: grpc 80/TCP\nTargetPort: 8080/TCP\nEndpoints: <none>\n")
                def execute(tool, args):
                    calls.append((tool,args))
                    return dict(error=error,observation=raw if error is None else "")
                def append(ledger, tool, args, value, problem):
                    ledger.append(step(-len(ledger.entries),tool,args,value,problem))
                registry = {"DescribeResource":NS(args_schema=Describe)}
                engine = NativeCDEA(f.ledger, ChargedNativeTools(NS(execute=execute), 5), registry, None, {})
                with patch.dict(sys.modules,{"shared_gap_loop":NS(append_observation=append)}):
                    engine.recover(reason, 5)
                    engine.recover(reason, 5)
                self.assertEqual(calls, [("DescribeResource",
                    dict(namespace="demo",resource_type="services",name="app"))])
                cause = next(c for c,_ in self.route_rows(f) if c.identity.startswith(SELECTOR+"@"))
                if error is None:
                    self.assertEqual(cause.conditions["L"], "supported")
                else:
                    self.assertEqual(cause.conditions["L"], "unknown")

    def test_read_only_path_available_in_nonstateful_native_cdea(self):
        from evidence_ledger import EvidenceLedger
        f = self.fixture(ledger_type=EvidenceLedger)
        self.inventory(f)
        self.assertEqual(len(self.checks(f)), 1)

    def test_same_name_does_not_bind_foreign_ambiguous_or_inactive_workload(self):
        for kwargs, body, namespace, error in (
            (dict(), SERVICE, "other", None),
            (dict(), SERVICE+SERVICE, "demo", None),
            (dict(), SERVICE.replace("ClusterIP", "ExternalName"), "demo", None),
            (dict(), SERVICE.replace("app ", "other "), "demo", None),
            (dict(), SERVICE, "demo", "not observed"),
            (dict(owners=False), SERVICE, "demo", None),
            (dict(pods=0), SERVICE, "demo", None),
            (dict(pods=2), SERVICE, "demo", None),
        ):
            with self.subTest(kwargs=kwargs, body=body, namespace=namespace, error=error):
                f = self.fixture(**kwargs)
                self.inventory(f, body, namespace, error)
                self.assertFalse(self.route_rows(f))
                self.assertFalse(self.checks(f))

    def test_conflicting_repeat_withdraws_inventory_only_path(self):
        f = self.fixture()
        self.inventory(f)
        self.assertTrue(self.checks(f))
        self.inventory(f, SERVICE.replace("app ", "other "))
        self.assertFalse(self.route_rows(f))
        self.assertFalse(self.checks(f))

    def test_named_service_context_uses_exact_selector_without_granting_a_finding(self):
        from pydantic import BaseModel
        class AppYaml(BaseModel):
            app_name:str
        f=self.fixture(pods=0,owners=False)
        f.append("services","app","Name: app\nNamespace: demo\nType: ClusterIP\n"
                 "Selector: app=app\nPort: api 80/TCP\nTargetPort: api/TCP\nEndpoints: <none>\n")
        registry={"GetAppYAML":NS(args_schema=AppYaml)}
        plan,_=NativeCDEA(f.ledger,NS(remaining=100),registry,None,{})._plan()
        [row]=[c for c in plan[1] if c.tool=="GetAppYAML"]
        self.assertEqual(row.arguments,{"app_name":"app"})
        self.assertFalse(row.condition_groups or row.decision_groups or row.competition_groups)
        [candidate]=[c for c,i in self.route_rows(f) if c.identity==PORT+"@app/app"]
        self.assertEqual(candidate.conditions,dict(B="unknown",M="unknown",L="unknown",X="unknown"))
        self.assertFalse(evaluate_snapshot_candidates(f.ledger,[],None,{},observable=True))
        f.named_template()
        plan,_=NativeCDEA(f.ledger,NS(remaining=100),registry,None,{})._plan()
        self.assertFalse(plan and any(c.tool=="GetAppYAML" for c in plan[1]))

    def test_named_service_context_does_not_guess_app_or_retry_ambiguous_evidence(self):
        for kind,selector in [("ExternalName","app=app"),("ClusterIP","app=other"),
                              ("ClusterIP","role=app")]:
            with self.subTest(kind=kind,selector=selector):
                f=self.fixture(pods=0,owners=False)
                f.append("services","app","Name: app\nNamespace: demo\n"
                         f"Type: {kind}\nSelector: {selector}\nPort: api 80/TCP\n"
                         "TargetPort: api/TCP\nEndpoints: <none>\n")
                self.assertFalse(self.route_rows(f))
