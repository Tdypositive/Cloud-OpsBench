"""Synthetic receipt and ordering controls for the offline phase 85 alternatives."""
from types import SimpleNamespace as NS
import unittest
from pydantic import BaseModel

from purpose85 import repeated, detail, endpoints, selectors, evidence, proposal


class Notice(unittest.TestCase):
    def fixture(self):
        def entry(i):
            return dict(tool="Read",step=i,args={"resource_type":"pods"},status="observed",
                        error=None,observation_sha256="same")
        def record(i):
            return dict(reason="offer",request=i+1,frontier=[dict(refs=[i],goals=["check"],
                        check=dict(tool="Read",arguments={"resource_type":"nodes"},basis=i))])
        return [entry(1),entry(3)],[record(1),dict(reason="carry"),record(3)]

    def test_duplicate_receipt_across_carry(self):
        entries,records = self.fixture()
        self.assertTrue(repeated(entries,records))
        records[1]["reason"]="no_new_receipt"
        self.assertFalse(repeated(entries,records))

    def test_new_or_unavailable_source(self):
        for change in [dict(observation_sha256="new"),dict(error="timeout"),dict(tool="Other"),
                       dict(args={"name":"other"}),dict(status="unknown")]:
            entries,records = self.fixture()
            entries[-1].update(change)
            self.assertFalse(repeated(entries,records))

    def test_new_competitor_or_unbound_ref(self):
        for change in [dict(goals=["other"]),dict(refs=[9]),dict(priority=[1])]:
            entries,records = self.fixture()
            records[-1]["frontier"][0].update(change)
            self.assertFalse(repeated(entries,records))


class ServiceArgs(BaseModel):
    resource_type:str
    namespace:str
    name:str|None=None
    output_wide:bool=False


class Scope(unittest.TestCase):
    header = "NAME TYPE CLUSTER-IP EXTERNAL-IP PORT(S) AGE SELECTOR\n"
    e = "NAME ENDPOINTS AGE\nx <none> 4s\ny <none> 4s\n"
    svc = ("Name: x\nNamespace: test\nType: ClusterIP\nSelector: role=api\nEndpoints:  \n")
    dep = ("Name: x\nNamespace: test\nPod Template:\n  Labels: role=api\n  Containers:\n")

    def setUp(self):
        self.raw = {}
        self.ledger = NS(namespace="test",entries=[],steps=[],raw=self.raw.get)
        self.reg = {k:NS(args_schema=ServiceArgs) for k in ("DescribeResource","GetResources")}
        self.check = dict(tool="GetResources",arguments={"namespace":"test","resource_type":"endpoints"},basis=1)
        self.add("deployments",self.dep,"x",describe=True)

    def add(self,kind,raw,name=None,*,describe=False,wide=False,ns="test",status="observed"):
        args = dict(resource_type=kind,namespace=ns)
        if name:
            args["name"] = name
        if wide:
            args["output_wide"] = True
        i=len(self.raw)+1
        self.raw[i]=raw
        self.ledger.entries.append(dict(tool="DescribeResource" if describe else "GetResources",
                                        args=args,step=i,status=status,error=None))
        self.ledger.steps.append(NS(observation=raw,action_input=args))

    def table(self, rows):
        return self.header+"".join(f"{n} ClusterIP 10.0.0.1 <none> 80/TCP 10s {s}\n" for n,s in rows)

    def facts(self):
        return evidence(self.ledger,{"role":"api"})

    def test_two_services_and_permutation(self):
        for names in (["x","y"],["renamed","alias"]):
            for pair in (names,names[::-1]):
                self.setUp()
                self.add("endpoints",self.e.replace("x ",names[0]+" ").replace("y ",names[1]+" "))
                self.add("services",self.table([(n,"role=api") for n in pair]),wide=True)
                self.assertEqual(self.facts()["paired"],set(names))

    def test_name_is_not_evidence_and_partial_selector_is_not_enough(self):
        self.add("endpoints",self.e)
        self.add("services",self.table([("x","role=api,tier=ui"),("y","role=api")]),wide=True)
        self.assertEqual(self.facts()["paired"],{"y"})

    def test_blank_alone_and_explicit_in_either_order(self):
        for first in (True,False):
            self.setUp()
            if not first:
                self.add("endpoints",self.e)
            self.add("svc",self.svc,"x",describe=True)
            if first:
                self.assertFalse(self.facts()["paired"])
                self.assertEqual(self.facts()["blank"],{"x"})
                self.add("endpoints",self.e)
            self.assertEqual(self.facts()["paired"],{"x"})

    def test_conflict_does_not_resolve_by_last_write(self):
        self.add("endpoints",self.e)
        self.add("service",self.svc,"x",describe=True)
        self.add("endpoints",self.e.replace("x <none>","x 10.0.0.2:80"))
        self.add("endpoints",self.e)
        self.assertFalse(self.facts()["paired"])

    def test_selector_conflict_or_foreign_namespace(self):
        self.add("endpoints",self.e)
        self.add("services",self.table([("x","role=api")]),wide=True,ns="elsewhere")
        self.assertFalse(self.facts()["paired"])
        self.add("services",self.table([("x","role=api")]),wide=True)
        self.add("services",self.table([("x","role=other")]),wide=True)
        self.assertFalse(self.facts()["paired"])

    def test_malformed_table_or_service(self):
        self.assertIsNone(endpoints(self.e+"x <none> 4s"))
        self.assertIsNone(endpoints(self.e.replace("<none>","...")))
        self.assertIsNone(selectors(self.table([("x","role=a"),("x","role=b")])))
        for raw in [self.svc.replace("Name: x","Name: y"),self.svc.replace("test","foreign"),
                    self.svc+"Endpoints: 10.0.0.1:80\n",self.svc.replace("Endpoints:","Missing:")]:
            self.assertIsNone(detail(raw,"test","x"))

    def test_only_supplement_an_unbound_empty_endpoint(self):
        def ask():
            return proposal(self.ledger,self.reg,self.check,"coverage",after_list=True)
        self.assertIsNone(ask())
        self.add("endpoints",self.e)
        self.assertEqual(ask()["basis"],2)
        self.assertEqual(ask()["arguments"],dict(namespace="test",resource_type="services",output_wide=True))
        self.add("services","unavailable",wide=True,status="unknown")
        self.assertIsNone(ask())

    def test_only_observed_same_namespace_hypothesis(self):
        def ask():
            return proposal(self.ledger,self.reg,self.check,"named")
        self.assertEqual(ask()["arguments"]["name"],"x")
        self.add("svc",self.svc,"x",describe=True)
        self.assertIsNone(ask())
        self.ledger.entries[0]["args"]["namespace"]="other"
        self.assertEqual(ask(),self.check)

    def test_exchange_requires_exact_explicit_row(self):
        def ask():
            return proposal(self.ledger,self.reg,self.check,"reuse")
        self.assertEqual(ask(),self.check)
        self.add("endpoints","NAME ENDPOINTS AGE\ny <none> 3s","y")
        self.assertEqual(ask(),self.check)
        self.add("endpoints","NAME ENDPOINTS AGE\nx <none> 3s","x")
        self.assertEqual(ask()["arguments"],dict(resource_type="services",namespace="test",output_wide=True))
        self.add("services",self.table([("x","role=api"),("y","role=api")]),wide=True)
        self.assertEqual(self.facts()["paired"],{"x","y"})
        self.assertEqual(ask(),self.check)

    def test_populated_foreign_and_unknown_are_not_empty(self):
        self.add("endpoints",self.e,ns="foreign")
        self.add("endpoints",self.e,status="unknown")
        self.add("endpoints","NAME ENDPOINTS AGE\nx 10.1.0.1:80 4s","x")
        self.assertFalse(self.facts()["empty"])
        for mode in ("baseline","reuse","coverage"):
            self.assertEqual(proposal(self.ledger,self.reg,self.check,mode),self.check)
        with self.assertRaises(ValueError):
            proposal(self.ledger,self.reg,self.check,"invalid")

    def test_cannot_retarget_unrelated_action(self):
        self.add("endpoints",self.e)
        for mode in ("named","coverage","reuse"):
            for kind in ("pods","resourcequota"):
                other = dict(self.check,arguments=dict(resource_type=kind,namespace="test"))
                self.assertEqual(proposal(self.ledger,self.reg,other,mode),other)
                self.assertIsNone(proposal(self.ledger,self.reg,other,mode,after_list=True))
