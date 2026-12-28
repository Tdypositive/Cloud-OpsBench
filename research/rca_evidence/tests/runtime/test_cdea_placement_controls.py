"""Exercise the CDEA bridge with native scheduling validators and receipts."""
from dataclasses import replace
import json
from types import SimpleNamespace as NS
import unittest
import sys
from unittest.mock import patch

from asrs_scheduling import CPU, SELECTOR, TAINT
from candidate_action_value import nway_tests
from cdea_candidate_sets import bounded_view
from cdea_online_state import OnlineLedger
from native_cdea_acquisition import NativeCDEA
from native_treatment import ChargedNativeTools
from test_cdea_placement_continuation import Describe, POD, RS, cluster, step


class PlacementControlTests(unittest.TestCase):
    def fixture(self, inventory=None, *, cordoned=True):
        ledger=OnlineLedger("example")
        pod=POD.replace("  server:\n","  server:\n    Requests:\n      cpu: 3\n")
        pod=pod.replace("3 node(s) didn't match Pod's node affinity/selector","3 Insufficient cpu")
        if not cordoned:
            pod=pod.replace("1 node(s) were unschedulable, 3 Insufficient cpu","4 Insufficient cpu")
            inventory_data=json.loads(cluster())
            for node in inventory_data["nodes"]:
                node["taints"]=[]
            inventory=json.dumps(inventory_data)
        ledger.append(step(1,"DescribeResource",dict(resource_type="pods",namespace="example",
                                                    name="sample-rs-p"),pod))
        ledger.append(step(2,"DescribeResource",dict(resource_type="replicasets",namespace="example",
                                                    name="sample-rs"),RS))
        ledger.append(step(3,"GetClusterConfiguration",{},cluster() if inventory is None else inventory))
        engine=NativeCDEA(ledger,NS(remaining=5),{"DescribeResource":NS(args_schema=Describe)},None,{})
        return ledger,engine

    def test_real_native_capacity_actions_receive_only_local_mechanism_control(self):
        ledger,engine=self.fixture()
        population=ledger.state["candidate_sets"]
        h=CPU+"@app/sample"
        self.assertEqual(ledger.state["V"][h],
                         dict(B="supported",M="unknown",L="unknown",X="unknown"))
        group,=population["sets"]
        self.assertEqual({x["predicate"] for x in group["placement_controls"][h]},{SELECTOR,TAINT})
        self.assertTrue(all(x["nodes"]==["fixture-1","fixture-2","fixture-3"]
                            and x["refs"]==[1,2,3] for x in group["placement_controls"][h]))
        self.assertNotIn("placement_controls",bounded_view(population)["sets"][0])
        plan,_=engine._plan()
        checks=plan[1]
        self.assertEqual(len(checks),3)
        for read in checks:
            tests=nway_tests(read,checks,0,population)
            local,=[x for x in tests if "captured_predicate_comparators" in x]
            self.assertEqual(local["condition"],"M")
            self.assertEqual(local["priority"],2)
            self.assertEqual(local["targets"],[h])
            self.assertEqual(len(local["batch"]),3)
            control,=local["captured_predicate_comparators"]
            self.assertEqual(control["reference_scope"],"captured_same_node_domain_not_attempt")
            self.assertEqual(nway_tests(read,[read],0,population),[])
        # An unrelated validator name or predicate gets no new credit.
        changed=[replace(read,candidate_read_capabilities=tuple(
            replace(c,predicate="some_other_predicate") for c in read.candidate_read_capabilities))
            for read in checks]
        self.assertTrue(all("captured_predicate_comparators" not in row
                            for row in nway_tests(changed[0],changed,0,population)))

    def test_control_fills_priority_gap_without_claiming_linkage(self):
        ledger,engine=self.fixture(cordoned=False)
        rankable=ledger.state["candidate_sets"]
        nominal=dict(rankable,sets=[{k:v for k,v in group.items() if k!="placement_controls"}
                                   for group in rankable["sets"]])
        plan,_=engine._plan()
        self.assertEqual(len(plan[1]),4)
        before=nway_tests(plan[1][0],plan[1],1,nominal)
        after=nway_tests(plan[1][0],plan[1],1,rankable)
        self.assertEqual({x["priority"] for x in before},{1})
        self.assertEqual({(x["condition"],x["priority"]) for x in after},{("M",2),("L",1)})
        self.assertEqual(ledger.state["V"][CPU+"@app/sample"]["L"],"unknown")

    def test_unreadable_or_conflicting_inventory_never_qualifies(self):
        ledger,_=self.fixture("unavailable")
        self.assertFalse(any("placement_controls" in g for g in ledger.state["candidate_sets"]["sets"]))
        ledger,_=self.fixture()
        ledger.append(step(4,"GetClusterConfiguration",{},cluster(second_fast=True)))
        self.assertFalse(any("placement_controls" in g for g in ledger.state["candidate_sets"]["sets"]))

    def run_batch(self, outcome):
        # Real fixture parsers: read exact Node identity, labels, taints,
        # allocatable and already allocated requests.
        inventory=json.loads(cluster())
        for node in inventory["nodes"]:
            node["allocatable"]={"cpu":"4"}
        ledger,engine=self.fixture(json.dumps(inventory))
        attempts=[]
        def execute(tool,args):
            name=args["name"]
            attempts.append(name)
            if outcome=="missing" and len(attempts)==2:
                return dict(observation=None,error="not captured")
            requests="1" if outcome=="nonblocking" else "2"
            if outcome=="partial" and len(attempts)==2:
                requests="1"
            return dict(error=None,observation=(f"Name: {name}\nLabels: pool=slow\nTaints: <none>\n"
                        f"Unschedulable: false\nAllocatable:\n  cpu: 4\n"
                        f"Allocated resources:\n  cpu {requests} (50%) 0 (0%)\n"))
        def append(ledger,tool,args,raw,error):
            ledger.append(step(-len(ledger.entries),tool,args,raw,error))
        engine.tools=ChargedNativeTools(NS(execute=execute),8)
        reason="extended_investigation_without_new_evidence"
        with patch.dict(sys.modules,{"shared_gap_loop":NS(append_observation=append)}):
            engine.recover(reason,8)
            if outcome=="missing":
                engine.recover(reason,8)
        return ledger,engine,attempts

    def test_real_recovery_completes_exact_batch_and_updates_linkage(self):
        ledger,engine,attempts=self.run_batch("blocking")
        self.assertEqual(sorted(attempts),["fixture-1","fixture-2","fixture-3"])
        h=CPU+"@app/sample"
        self.assertEqual(ledger.state["V"][h],
                         dict(B="supported",M="supported",L="supported",X="unknown"))
        finding=ledger.state["Q"][h]["conditions"]["L"]
        self.assertEqual({ref for ref in finding["positive"] if ref<0},{-3,-4,-5})
        self.assertEqual(sum(r.get("trigger")=="same_scope_capacity_batch_continuation"
                             for r in engine.records),2)

    def test_capacity_recovery_stops_without_assuming_unread_nodes_or_full_linkage(self):
        for outcome,count,mechanism in (("missing",2,"supported"),("partial",2,"supported"),
                                        ("nonblocking",1,"unknown")):
            with self.subTest(outcome=outcome):
                ledger,engine,attempts=self.run_batch(outcome)
                self.assertEqual(len(attempts),count)
                self.assertEqual(len(set(attempts)),count)
                self.assertEqual(ledger.state["V"][CPU+"@app/sample"],
                                 dict(B="supported",M=mechanism,L="unknown",X="unknown"))
