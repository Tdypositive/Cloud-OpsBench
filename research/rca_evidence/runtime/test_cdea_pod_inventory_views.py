"""Regression of CDEA-only nomination from a single frozen incident's Pod projections."""
from types import SimpleNamespace as NS
import unittest
from pydantic import BaseModel

from evidence_ledger import EvidenceLedger
from cdea_pod_inventory_views import congruent_pod_check
from asrs_workload import discover_pod_checks
from cdea_workload_discovery import workload_discovery


class Describe(BaseModel):
    resource_type: str
    namespace: str
    name: str


class Get(BaseModel):
    resource_type: str
    namespace: str
    name: str | None = None
    output_wide: bool = False
    show_labels: bool = False


NS0 = "example"
BASE = "NAME READY STATUS RESTARTS AGE\napp-rs-a 1/1 Running 0 1m\nother-a 1/1 Running 1 (26s ago) 2m31s\n"
WIDE = "NAME READY STATUS RESTARTS AGE IP NODE NOMINATED NODE READINESS GATES\napp-rs-a 1/1 Running 0 1m 10.0.0.2 n-1 <none> <none>\nother-a 1/1 Running 1 (26s ago) 2m31s 10.0.0.3 n-2 <none> <none>\n"
LABEL = "NAME READY STATUS RESTARTS AGE LABELS\napp-rs-a 1/1 Running 0 1m app=app\nother-a 1/1 Running 1 (26s ago) 2m31s app=other\n"
DEP = "Name: app\nNamespace: example\nNewReplicaSet: app-rs (1/1 replicas created)\n"
SVC = "Name: app\nNamespace: example\nSelector: app=app\n"


class ProjectionTest(unittest.TestCase):
    def new(self):
        self.l = EvidenceLedger(NS0)

    def add(self,t,a,raw,err=None):
        self.l.append(NS(step_id=len(self.l.entries)+1, action_name=t,
            action_input=a, observation=raw, error=err))

    def dep(self,raw=DEP,**a):
        self.add("DescribeResource",dict(namespace=NS0,name="app",resource_type="deployments")|a,raw)

    def inv(self,raw,err=None,**args):
        self.add("GetResources",dict(namespace=NS0,resource_type="pods")|args,raw,err)

    def item(self):
        return congruent_pod_check(self.l,"app")

    def setUp(self):
        self.new();self.dep()

    def test_join_orientation_nominates_only_read(self):
        for flags1,t1,flags2,t2 in [({},BASE,{"output_wide":True},WIDE),
               ({"output_wide":True},WIDE,{},BASE),({},BASE,{"show_labels":True},LABEL),
               ({"show_labels":True},LABEL,{"output_wide":True},WIDE)]:
            with self.subTest(flags1=flags1,flags2=flags2):
                self.setUp();self.inv(t1,**flags1);self.inv(t2,**flags2)
                item,refs=self.item()
                self.assertEqual(refs,(1,2,3));self.assertEqual(item["tool"],"DescribeResource")
                self.assertEqual(item["arguments"],dict(resource_type="pods",namespace=NS0,name="app-rs-a"))
                self.assertEqual(item["basis"],2)
                self.assertEqual(len(self.l.entries),3)
                self.assertFalse(self.l.facts("pod"))

    def test_same_mode_alone_is_not_new_evidence(self):
        self.inv(BASE);self.inv(BASE);self.assertEqual(self.item(),(None,()))

    def test_duplicate_legal_receipt_no_extra_episode(self):
        self.inv(BASE);self.inv(WIDE,output_wide=True);self.inv(WIDE,output_wide=True)
        self.assertEqual(self.item()[1],(1,2,3,4))

    def test_changed_shared_column_even_on_unrelated_other_row(self):
        for key in ["1/1","Running","1 (26s ago)","26s ago","2m31s","other-a"]:
            with self.subTest(key=key):
                self.setUp();self.inv(BASE)
                self.inv(WIDE.replace(key,{"1/1":"0/1","Running":"Pending","1 (26s ago)":"2 (26s ago)","26s ago":"27s ago","2m31s":"2m32s","other-a":"other-b"}[key]),output_wide=True)
                self.assertEqual(self.item(),(None,()))

    def test_complete_name_set_duplicate_and_extra_lines(self):
        extra="app-rs-b 0/1 Pending 0 1m <none> <none> <none> <none>\n"
        for new in [WIDE+extra,WIDE+WIDE.splitlines()[-1],WIDE.splitlines()[0]+"\n"+WIDE.splitlines()[1],WIDE+"warning: truncated",
                    WIDE.replace("n-1 <none>","n-1 UNKNOWN <none>"),WIDE.replace("10.0.0.2","not-an-ip")]:
            with self.subTest():
                self.setUp();self.inv(BASE);self.inv(new, output_wide=True)
                self.assertEqual(self.item(),(None,()))

    def test_repeated_same_projection_must_not_hide_novel_other_columns(self):
        for flags,raw,replacement in [
                ({"output_wide":True},WIDE,WIDE.replace("n-1","n-9")),
                ({"output_wide":True},WIDE,WIDE.replace("10.0.0.2","10.0.0.9")),
                ({"show_labels":True},LABEL,LABEL.replace("app=app","app=different"))]:
            with self.subTest():
                self.setUp();self.inv(raw,**flags);self.inv(BASE);self.inv(replacement,**flags)
                self.assertEqual(self.item(),(None,()))

    def test_wrong_header_flags_and_unbound_other_scopes_do_not_join(self):
        for raw,flags in [(WIDE,{"show_labels":True}),(LABEL,{"output_wide":True}),(WIDE,{"output_wide":True,"namespace":"elsewhere"}),
                          (WIDE,{"output_wide":True,"name":"app-rs-a"}),(WIDE,{"output_wide":True,"label_selector":"app=app"}),
                          (WIDE,{"output_wide":True,"resource_type":"pod "}), (WIDE,{"output_wide":True,"show_labels":True}),
                          (WIDE,{"output_wide":"true"}),(WIDE,{"output_yaml":True})]:
            with self.subTest(flags=flags):
                self.setUp();self.inv(BASE);self.inv(raw,**flags);self.assertEqual(self.item(),(None,()))

    def test_third_filtered_named_and_failure_refuse_even_if_two_full_views_agree(self):
        for bad,flags in [(BASE.replace("Running","Pending"),{"name":"app-rs-a"}),(BASE,{"name":"another-name"}),
                          (LABEL,{"label_selector":"app=app"}),("Connection failed",{}),("Error: not available",{})]:
            with self.subTest(flags=flags):
                self.setUp();self.inv(BASE);self.inv(WIDE,output_wide=True);self.inv(bad,**flags)
                self.assertEqual(self.item(),(None,()))
        self.setUp();self.inv(BASE);self.inv(WIDE,output_wide=True);self.inv(BASE,namespace="other",name="app-rs-a")
        self.assertEqual(self.item()[1],(1,2,3))

    def test_conflicting_or_unbound_deployment_cannot_supply_target(self):
        for raw,flags in [(DEP.replace("app-rs (","other-rs ("),{}),(DEP.replace("example","elsewhere"),{}),
                          (DEP+"Name: app\n",{}),("Error: absent",{}),(DEP,{"namespace":"other"})]:
            with self.subTest():
                self.new();self.dep(raw,**flags);self.inv(BASE);self.inv(WIDE,output_wide=True)
                self.assertEqual(self.item(),(None,()))
        self.setUp();self.inv(BASE);self.inv(WIDE,output_wide=True);self.dep(DEP.replace("app-rs (","old-rs ("))
        self.assertEqual(self.item(),(None,()))

    def test_genuine_multiple_replicas_keep_ambiguity(self):
        self.inv(BASE.replace("other-a","app-rs-b"));self.inv(WIDE.replace("other-a","app-rs-b"),output_wide=True)
        self.assertEqual(self.item(),(None,()))

    def test_no_cross_incident_ledger_join(self):
        self.inv(BASE);l1=self.l;self.setUp();self.inv(WIDE,output_wide=True)
        self.assertEqual(self.item(),(None,()));self.l=l1;self.assertEqual(self.item(),(None,()))

    def test_actual_cdea_vs_shared_validator_route(self):
        self.inv(BASE);self.inv(WIDE,output_wide=True)
        self.add("DescribeResource",dict(namespace=NS0,resource_type="services",name="app"),SVC)
        old={};discover_pod_checks(self.l,"app",old);self.assertNotIn("graded_binding_next_checks",old)
        registry={"GetResources":NS(args_schema=Get),"DescribeResource":NS(args_schema=Describe)}
        ((check,refs),)=workload_discovery(self.l,registry,None)
        self.assertEqual((check.role,check.arguments["name"],refs),("service_workload_discovery","app-rs-a",{1,2,3,4}))
        self.add("DescribeResource",dict(namespace=NS0,resource_type="pods",name="app-rs-a"),"Connection failed")
        self.assertEqual(workload_discovery(self.l,registry,None),[])

