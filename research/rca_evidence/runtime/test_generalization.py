"""Metamorphic tests over independent synthetic observations, never benchmark labels.

Preserve mechanism relationships under renaming and numeric changes; alter
the mechanism for counterfactual controls. Compare verdicts and source
references, not exact lexical tie-breaking between equally feasible actions.
"""
import itertools
import json
import random
import re
import unittest
from types import SimpleNamespace

from asrs_bounded import graded_decide
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_workload import PROTOCOL, SELECTOR, PORT, DNS, IMAGE, service_conditions, startup_conditions
from asrs_runtime_faults import LIVE_PORT, LIVE_PROTOCOL, runtime_conditions
from asrs_scheduling import SELECTOR as NODE_SELECTOR, CORDON, CORDON_TAINT, CPU, scheduling_conditions
from asrs_component_effect import component_candidate
from asrs_quota_context import captured_quota_inventory
from cdea import Action, Branch, Question, select
from cdea_actions import select_check
from advisor_plan import current_choices, validator_advice
from evidence_ledger import EvidenceLedger
import test_asrs_workload as workload
import test_asrs_runtime_faults as runtime
import test_asrs_scheduling_integration as scheduling
import test_asrs_component_effect as component
import test_asrs_quota_context as quota
import test_advisor_plan as advisor


def substitute(text, replacements):
    if not replacements:
        return text
    pattern = re.compile("|".join(re.escape(key) for key in sorted(replacements, key=len, reverse=True)))
    return pattern.sub(lambda m: replacements[m[0]], text)


def rename_values(value, replacements):
    if isinstance(value, str):
        return substitute(value, replacements)
    if isinstance(value, dict):
        return {key: rename_values(v,replacements) for key,v in value.items()}
    if isinstance(value, list):
        return [rename_values(v,replacements) for v in value]
    return value


def clone(ledger, replacements=None, *, order=None):
    replacements = replacements or {}
    result = EvidenceLedger(substitute(ledger.namespace, replacements))
    reference_map = {}
    for index in (range(len(ledger.steps)) if order is None else order):
        step = ledger.steps[index]
        ref = len(result.entries)+1
        reference_map[step.step_id] = ref
        result.append(SimpleNamespace(step_id=ref, action_type="tool", action_name=step.action_name,
            action_input=rename_values(step.action_input,replacements),
            observation=substitute(step.observation or "",replacements),error=step.error))
    return result, reference_map


def identities(app, ns, port, ip):
    # Preserve the conventional label KEY and the canonical target TYPE.
    return {"app-rs-p":app+"-v7-x", "app-rs":app+"-v7", "Deployment/app":"Deployment/"+app,
            "Name: app\n":"Name: "+app+"\n","app=app":"app="+app,"application=app":"application="+app,
            "demo":ns,"8080":str(port),"10.0.0.1":ip}


def rename_workload_args(ledger, replacements, app):
    renamed, refs = clone(ledger,replacements)
    # Bare object name is distinct from the label key and target type.
    for step in renamed.steps:
        for key in ("name","app_name","service_name"):
            if step.action_input.get(key) == "app":
                step.action_input[key] = app
    # Rebuild all observation receipts after parameter substitution.
    return clone(renamed)[0], refs


def gate(ledger, cause, target):
    rows = evaluate_snapshot_candidates(ledger,[{"root_cause":cause,"fault_object":target}],None,{})
    result = graded_decide(rows,proposed=cause+"@"+target,format_valid=True,remaining_tools=0,remaining_models=0)
    candidate = next(c for c,_ in rows if c.identity == cause+"@"+target)
    return candidate, result


def route_fixture(**kwargs):
    f = workload.WorkloadTest()
    f.setUp()
    f.append("pods",f.name,f.running)
    f.owners()
    f.service(**kwargs)
    return f.ledger


class GeneralizationTest(unittest.TestCase):
    def test_route_identity_port_ip_invariance(self):
        source = route_fixture(proto="UDP")
        baseline, base = gate(source,PROTOCOL,"app/app")
        self.assertEqual(base["terminal_status"],"resolved_bounded_local")
        for app,ns,port,ip in (("cart-api","team-west",12345,"172.16.8.90"),
                                ("zeta","tenant-9",4317,"192.168.22.4"),
                                ("blue-v2","stage-a",32001,"10.44.0.8")):
            with self.subTest(app=app,port=port):
                ledger, refs = rename_workload_args(source,identities(app,ns,port,ip),app)
                actual,result = gate(ledger,PROTOCOL,"app/"+app)
                self.assertEqual(actual.conditions,baseline.conditions)
                self.assertEqual(result["terminal_status"],base["terminal_status"])
                self.assertEqual(actual.linkage.positive,{refs[r] for r in baseline.linkage.positive})
                self.assertEqual(result["bounded_certificate"]["coverage_refs"],[1,2,3,4])
                wrong,_ = service_conditions(ledger,{"root_cause":PROTOCOL,"fault_object":"app/other"})
                self.assertEqual(wrong.binding.verdict,"unknown")

    def test_route_counterfactual_and_multiple_faults(self):
        for kwargs,cause,expected in [
            (dict(proto="UDP"),PROTOCOL,"resolved_bounded_local"),
            (dict(),PROTOCOL,"stalled"),
            (dict(selector="application=app",endpoint=""),SELECTOR,"resolved_bounded_local"),
            (dict(selector="application=app",endpoint="",proto="UDP"),SELECTOR,"provisionally_resolved"),
            (dict(selector="application=app",endpoint="",port=8081),SELECTOR,"provisionally_resolved")]:
            with self.subTest(kwargs=kwargs):
                ledger,_ = rename_workload_args(route_fixture(**kwargs),identities("cart-api","stage-b",14080,"172.18.9.5"),"cart-api")
                candidate,result = gate(ledger,cause,"app/cart-api")
                self.assertEqual(result["terminal_status"],expected)
                self.assertNotEqual(candidate.conditions["X"],"supported")
                if expected != "resolved_bounded_local":
                    self.assertNotEqual(result["decision"],"accept")
                    self.assertIsNone(result["bounded_certificate"])

    def test_independent_route_reads_permutation_preserves_verdict_and_refs(self):
        original = route_fixture(proto="UDP")
        lead,base = gate(original,PROTOCOL,"app/app")
        for order in itertools.permutations(range(4)):
            with self.subTest(order=order):
                ledger,refs = clone(original,order=order)
                actual,result = gate(ledger,PROTOCOL,"app/app")
                self.assertEqual(actual.conditions,lead.conditions)
                self.assertEqual(result["terminal_status"],base["terminal_status"])
                self.assertEqual(actual.binding.positive,{refs[r] for r in lead.binding.positive})
                self.assertEqual(actual.linkage.positive,{refs[r] for r in lead.linkage.positive})

    def test_two_independently_bound_faults_cannot_confirm_one(self):
        first = route_fixture(proto="UDP")
        second,_ = rename_workload_args(route_fixture(selector="application=app",endpoint=""),
                        identities("billing","demo",12345,"172.16.8.90"),"billing")
        for step in second.steps:
            first.append(SimpleNamespace(step_id=len(first.steps)+1,action_type="tool",action_name=step.action_name,
                action_input=step.action_input,observation=step.observation,error=step.error))
        _,result = gate(first,PROTOCOL,"app/app")
        self.assertEqual(result["decision"],"abstain")
        self.assertIn(SELECTOR+"@app/billing",result["local_bml_candidates"])

    def test_startup_image_identity_change_and_wrong_image_control(self):
        f = workload.WorkloadTest()
        f.setUp()
        f.append("pods",f.name,f.waiting("dial tcp: lookup registry.example.net on 127.0.0.53:53: no such host"))
        f.owners()
        replacements = identities("inventory","stage-c",18080,"172.20.1.8") | {"registry.example.net/app:v1":"mirror.example.org/inventory:v9","registry.example.net":"mirror.example.org"}
        ledger,_ = rename_workload_args(f.ledger,replacements,"inventory")
        proposal = {"root_cause":DNS,"fault_object":"app/inventory"}
        candidate,_ = startup_conditions(ledger,proposal)
        self.assertEqual(candidate.conditions,dict(B="supported",M="supported",L="supported",X="unknown"))
        # Mutate only the event identity, not the actual container image.
        changed,_ = clone(ledger,{'pull image "mirror.example.org/inventory:v9"':'pull image "mirror.example.org/other:v2"'})
        wrong,_ = startup_conditions(changed,proposal)
        self.assertNotEqual(wrong.linkage.verdict,"supported")

    def test_runtime_numeric_port_and_ip_invariance(self):
        f = runtime.RuntimeBindingTest()
        f.setUp()
        f.append("pods","app-rs-p",f.raw)
        f.owners()
        for port,ip in ((18081,"172.22.2.8"),(43210,"192.168.77.3")):
            ledger,_ = rename_workload_args(f.ledger,identities("worker-api","stage-d",port,ip)|{"9555":str(port)},"worker-api")
            proposal = {"root_cause":LIVE_PROTOCOL,"fault_object":"app/worker-api"}
            candidate,_ = runtime_conditions(ledger,proposal)
            self.assertEqual(candidate.conditions,dict(B="supported",M="supported",L="supported",X="unknown"))
            fixed,_ = clone(ledger,{f"http-get http://:{port}/":f"grpc <pod>:{port}"})
            self.assertNotEqual(runtime_conditions(fixed,proposal)[0].linkage.verdict,"supported")

    def test_scheduling_node_count_and_partial_constraints(self):
        for count in (2,3,5):
            f = scheduling.SchedulingIntegrationTest()
            f.setUp()
            f.pending(f"0/{count+1} nodes are available: 1 node(s) were unschedulable, "
                      f"{count} node(s) didn't match Pod's node affinity/selector.")
            f.cluster(*(f.node("pool-node-"+str(i),"slow") for i in range(count)),
                      f.node("reserve-node","fast",[CORDON_TAINT+":NoSchedule"]))
            lead,result = gate(f.ledger,NODE_SELECTOR,"app/app")
            self.assertEqual(lead.linkage.verdict,"supported")
            self.assertEqual(result["terminal_status"],"provisionally_resolved")
            self.assertEqual(result["contributing_constraints"][0]["blocked_nodes"],["reserve-node"])
            self.assertEqual(len(result["contributing_constraints"][0]["unblocked_by_this_constraint"]),count)
            repaired,_ = clone(f.ledger,{'"pool": "slow"':'"pool": "fast"'})
            self.assertNotEqual(scheduling_conditions(repaired,{"root_cause":NODE_SELECTOR,"fault_object":"app/app"})[0].linkage.verdict,"supported")

    def test_cpu_capacity_scales_and_sufficient_capacity_blocks_linkage(self):
        for scale in (1,2,5):
            f = scheduling.SchedulingIntegrationTest()
            f.setUp()
            f.pending("0/2 nodes are available: 2 Insufficient cpu.",selector="<none>",
                      requests=f"    Requests:\n      cpu: {3*scale}\n")
            f.cluster(f.node("x1","fast",cpu=str(4*scale)),f.node("z9","fast",cpu=str(4*scale)))
            for node in ("x1","z9"):
                f.describe("nodes",node,f"Name: {node}\nLabels: pool=fast\n        zone=east\n"
                           f"Taints: <none>\nUnschedulable: false\nAllocatable:\n  cpu: {4*scale}\n"
                           f"Allocated resources:\n  Resource Requests Limits\n  cpu {2*scale} (50%) 0 (0%)\nEvents: <none>\n")
            self.assertEqual(f.evaluate(CPU)[0].linkage.verdict,"supported")
            fixed,_ = clone(f.ledger,{f"cpu: {3*scale}\n":f"cpu: {scale}\n"})
            self.assertNotEqual(scheduling_conditions(fixed,{"root_cause":CPU,"fault_object":"app/app"})[0].linkage.verdict,"supported")

    def test_quota_inventory_renaming_and_numeric_consistency(self):
        for name,ns,used,hard in (("q-1","stage-q",2,8),("tenant-limit","west",700,900)):
            args = {"namespace":ns,"resource_type":"resourcequota"}
            a=SimpleNamespace(id=3,tool="GetResources",arguments=args,
                text=f"NAME AGE REQUEST LIMIT\n{name} 10s requests.cpu: {used}/{hard}\n")
            b=SimpleNamespace(id=4,tool="DescribeResource",arguments=args|{"name":name},
                text=f"Name: {name}\nNamespace: {ns}\nResource Used Hard\nrequests.cpu {used} {hard}\n")
            report=captured_quota_inventory({3:a,4:b},ns,{1,2},2)
            self.assertEqual(report["state"],"cross_checked_displayed_inventory")
            self.assertEqual(report["attempt_coverage"],"unverified")
            b.text=b.text.replace(f"{used} {hard}",f"{used} {hard+1}")
            self.assertEqual(captured_quota_inventory({3:a,4:b},ns,{1,2},2)["state"],"inventory_detail_disagreement")

    def test_component_node_renaming_and_wrong_placement(self):
        for name in ("edge-host-7","cluster-b-node"):
            f=component.ComponentEffectTest()
            f.setUp()
            f.status()
            f.node_read()
            f.pod()
            ledger,_=clone(f.ledger,{"worker-a":name,"demo":"tenant-x"})
            proposal={"root_cause":"containerd_unavailable","fault_object":"node/"+name}
            candidate,_=component_candidate(ledger,proposal)
            self.assertEqual(candidate.conditions,dict(B="supported",M="supported",L="supported",X="unknown"))
            changed,_=clone(ledger,{"Node: "+name+"/":"Node: unrelated/"})
            self.assertNotEqual(component_candidate(changed,proposal)[0].linkage.verdict,"supported")

    def test_cdea_renaming_preserves_feasible_objective_not_lexical_ties(self):
        for names in (("a","b","c"),("zz","aa","mm"),("target-9","target-2","target-1")):
            first,second,discovery=names
            actions=[Action(first,frozenset({"dependency"})),Action(second,frozenset({"effect"}),frozenset({"dependency"})),
                     Action(discovery,frozenset({"inventory"}))]
            q=Question("diagnosis",(Branch("link",frozenset({"dependency","effect"}),"effect",True),
                                    Branch("discover",frozenset({"inventory"}),"context")))
            result=select(q,set(),actions,set(),2,"cdea")
            self.assertEqual(result["selected"],first)
            self.assertEqual(result["local_link_test_priority"]["nominal_costs"][first],2)
            self.assertEqual(select(q,set(),actions,set(),1,"cdea")["selected"],discovery)
            self.assertEqual(result["verified_slots"],[])

    def test_candidate_advisor_ignores_untrusted_case_metadata(self):
        # Identical diagnostic observations, deliberately different fake labels.
        f=runtime.RuntimeBindingTest()
        f.setUp()
        f.append("pods","app-rs-p",f.raw)
        # A displayed unhealthy event generates an observed candidate
        # even before its owner chain has been read.
        ledger,_=clone(f.ledger)
        with validator_advice(None,{}):
            outputs=[]
            for metadata in ({"namespace":"demo","case_id":"fake-1","root_cause":PROTOCOL},
                             {"namespace":"demo","case_id":"fake-999","root_cause":SELECTOR,
                              "fault_category":"unrelated","ground_truth":{"root_cause":IMAGE}}):
                state=SimpleNamespace(metadata=metadata,history=ledger.steps)
                result=current_choices(state,{"DescribeResource":SimpleNamespace(args_schema=advisor.Describe)},3)
                self.assertIsNotNone(result)
                outputs.append([(c.signature,c.evidence_refs) for c in result[1]])
            self.assertEqual(outputs[0],outputs[1])

    def test_declared_unsupported_label_convention_stays_unknown(self):
        # Document an adapter limitation rather than silently equating a
        # different label scheme with the original application identity.
        original=route_fixture(proto="UDP")
        changed,_=clone(original,{"Labels: app=app":"Labels: component=app","Selector: app=app":"Selector: component=app"})
        candidate,result=gate(changed,PROTOCOL,"app/app")
        self.assertEqual(candidate.binding.verdict,"unknown")
        self.assertNotEqual(result["decision"],"accept")


if __name__ == "__main__":
    unittest.main()
