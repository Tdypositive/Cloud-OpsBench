"""Positive node/Pod effects, identity and contradictory-source regressions."""
import unittest
from types import SimpleNamespace
from evidence_ledger import EvidenceLedger
from asrs_component_effect import local_effect
from asrs_snapshot import evaluate_snapshot_candidates


class ComponentEffectTest(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger("demo")
        self.info = {}
        self.node = "worker-a"

    def append(self, tool, args, raw):
        self.ledger.append(SimpleNamespace(step_id=len(self.ledger.entries)+1, action_name=tool,
            action_input=args, observation=raw, error=None))

    def status(self, component="containerd", value="inactive (dead)", node=None):
        node = node or self.node
        self.append("CheckNodeServiceStatus", {"node_name":node, "service_name":component},
            f"Service: {component}\nNode: {node}\nStatus: {component}.service\n    Active: {value}\n")

    def node_read(self, component="containerd", text=None):
        ready = ("False  Fri 02 Jan 2026 12:33:59 +0800  Fri 02 Jan 2026 12:32:59 +0800  KubeletNotReady  container runtime is down"
                 if component == "containerd" else "Unknown  timestamp timestamp  NodeStatusUnknown  Kubelet stopped posting node status.")
        raw = (f"Name: {self.node}\nConditions:\n  Ready {ready}\n"
               "Non-terminated Pods: (1 in total)\n  Namespace Name CPU Requests\n"
               "  --------- ---- ------------\n  demo p 100m (1%)\nAllocated resources:\n")
        self.append("DescribeResource",{"resource_type":"nodes","name":self.node},text or raw)

    def pod(self, component="containerd", node=None, name="p", ns="demo"):
        node = node or self.node
        event = ('  Warning FailedCreatePodSandBox 62s kubelet Failed to create pod sandbox: dial unix /run/containerd/containerd.sock: connect: no such file or directory'
                 if component=="containerd" else "  Warning NodeNotReady 91s node-controller Node is not ready")
        self.append("DescribeResource",{"resource_type":"pods","name":name,"namespace":ns},
            f"Name: {name}\nNamespace: {ns}\nNode: {node}/10.0.0.1\nStatus: Pending\nEvents:\n{event}\n")

    def test_missing_evidence_has_anchored_reads(self):
        self.status()
        self.assertIsNone(local_effect(self.ledger,self.node,"containerd",self.info))
        self.assertEqual(self.info["next_checks"][0]["basis"],1)
        self.node_read()
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(m.positive,{1,2})
        self.assertEqual(l.verdict,"unknown")
        self.assertEqual(self.info["next_checks"][0]["basis"],2)
        self.assertEqual(self.info["next_checks"][0]["arguments"]["name"],"p")

    def test_exact_node_and_pod_support_both_components(self):
        for component in ("containerd","kubelet"):
            self.setUp()
            self.status(component)
            self.node_read(component)
            self.pod(component)
            m,l = local_effect(self.ledger,self.node,component,self.info)
            self.assertEqual(m.positive,{1,2})
            self.assertEqual(l.positive,{1,2,3})
            self.assertEqual(self.info["component_effect"]["pod_witnesses"],{"p":[3]})

    def test_other_node_and_unlisted_pod_never_supply_link(self):
        self.status()
        self.node_read()
        self.pod(node="worker-b")
        self.pod(name="q")
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(l.verdict,"unknown")

    def test_active_or_conflicting_status_blocks_effect(self):
        self.status()
        self.status(value="active (running)")
        self.node_read()
        self.pod()
        self.assertIsNone(local_effect(self.ledger,self.node,"containerd",self.info))

    def test_conflicting_node_read_preserved(self):
        self.status()
        self.node_read()
        self.node_read(text="Name: worker-a\nConditions:\n  Ready True timestamp timestamp KubeletReady healthy\n")
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(m.verdict,"conflict")
        self.assertEqual(l.verdict,"unknown")

    def test_conflicting_pod_read_preserved(self):
        self.status()
        self.node_read()
        self.pod()
        self.pod(node="worker-b")
        m,l = local_effect(self.ledger,self.node,"containerd",self.info)
        self.assertEqual(m.verdict,"supported")
        self.assertEqual(l.verdict,"conflict")

    def test_dispatch_does_not_depend_on_archived_component_rule_catalog(self):
        from asrs_bounded import graded_decide
        self.status()
        self.node_read()
        self.pod()
        self.status("kubelet","active (running)")
        rows = evaluate_snapshot_candidates(self.ledger, [], None, {})
        self.assertEqual(len(rows),2)
        result = graded_decide(rows, proposed="containerd_unavailable@node/worker-a",
            format_valid=True, remaining_tools=0, remaining_models=0)
        self.assertEqual(result["terminal_status"],"resolved_bounded_local")
        self.assertEqual(result["decision"],"accept")
        self.assertEqual(result["conditions"]["containerd_unavailable@node/worker-a"],
                         dict(B="supported",M="supported",L="supported",X="unknown"))
        self.assertEqual(result["bounded_certificate"]["domain"],"captured_runtime_operation_provider_state_predicates")

    def test_stopped_status_generates_observed_proposals_without_labels(self):
        from asrs_snapshot import observed_proposals
        self.status()
        props = observed_proposals(self.ledger)
        self.assertEqual({(p["root_cause"],p["fault_object"]) for p in props},
            {("containerd_unavailable","node/worker-a"),("kubelet_unavailable","node/worker-a")})


    def evaluate(self, component="containerd", proposals=()):
        cause = component + "_unavailable"
        return evaluate_snapshot_candidates(self.ledger,
            [{"root_cause": cause, "fault_object": "node/" + self.node}, *proposals], None, {})

    def gate(self, rows, component="containerd", **kwargs):
        from asrs_bounded import graded_decide
        return graded_decide(rows, proposed=component+"_unavailable@node/"+self.node,
            format_valid=True, **(dict(remaining_tools=0, remaining_models=0) | kwargs))

    def witnesses(self, component="containerd", omit=(), wrong_node=None):
        for name in ("containerd","kubelet","kube-proxy","kube-scheduler"):
            if name != component and name not in omit:
                self.status(name,"active (running)",node=wrong_node)

    def test_positive_component_certificate_both_mechanisms_preserves_global_unknown(self):
        from asrs_decision import decide
        for component in ("containerd","kubelet"):
            with self.subTest(component=component):
                self.setUp()
                self.status(component)
                self.node_read(component)
                self.pod(component)
                self.witnesses(component)
                rows = self.evaluate(component)
                result = self.gate(rows,component)
                self.assertEqual(result["decision"],"accept")
                self.assertEqual(result["terminal_status"],"resolved_bounded_local")
                self.assertEqual(result["bounded_certificate"]["domain"],"captured_same_node_stopped_service_predicates")
                self.assertEqual(result["bounded_certificate"]["coverage_refs"],[1,2,3,4,5,6])
                self.assertEqual(len(result["bounded_certificate"]["rival_counterwitnesses"]),3)
                self.assertEqual(result["conditions"][component+"_unavailable@node/"+self.node]["X"],"unknown")
                strict = decide([c for c,_ in rows],scope="snapshot",
                    proposed=component+"_unavailable@node/"+self.node,format_valid=True,
                    remaining_tools=0,remaining_models=0)
                self.assertEqual(strict["decision"],"abstain")

    def test_missing_wrong_node_stopped_conflicting_or_unavailable_rival_blocks_certificate(self):
        for variant in ("missing","other_node","stopped","conflicting","unavailable"):
            with self.subTest(variant=variant):
                self.setUp()
                self.status()
                self.node_read()
                self.pod()
                if variant == "other_node":
                    self.witnesses(wrong_node="worker-b")
                else:
                    self.witnesses(omit=("kubelet",) if variant in {"missing","stopped","unavailable"} else ())
                    if variant in {"stopped","conflicting"}:
                        self.status("kubelet","inactive (dead)")
                    elif variant == "unavailable":
                        self.append("CheckNodeServiceStatus",{"node_name":self.node,"service_name":"kubelet"},"Connection failed")
                result = self.gate(self.evaluate())
                self.assertNotEqual(result["decision"],"accept")
                self.assertIsNone(result["bounded_certificate"])

    def test_component_certificate_does_not_override_other_material_candidate(self):
        from asrs_decision import Candidate, Finding
        self.status()
        self.node_read()
        self.pod()
        self.witnesses()
        rows = self.evaluate()
        p = Finding(frozenset({1}))
        rows.append((Candidate("other@node/worker-b","snapshot",p,p,Finding(),Finding()),
                     {"candidate_source":"draft","competition_scope_key":["other"]}))
        result = self.gate(rows)
        self.assertEqual(result["decision"],"abstain")
        self.assertIn("other@node/worker-b",result["material_rivals"])

    def test_component_certificate_plans_complete_batch_with_real_scope(self):
        import json
        from pydantic import BaseModel
        from types import SimpleNamespace
        from snapshot_read_plan import snapshot_read_plan

        class NodeStatus(BaseModel):
            node_name: str
            service_name: str

        self.status()
        self.node_read()
        self.pod()
        registry = {"CheckNodeServiceStatus":SimpleNamespace(args_schema=NodeStatus)}
        proposed = "containerd_unavailable@node/"+self.node
        def plan(budget, strategy="cdea", attempted=()):
            return snapshot_read_plan(self.evaluate(),proposed,self.ledger,registry,attempted,budget,
                strategy,investigate_competitors=True,include_material_rivals=True)
        for strategy in ("cdea","direct_fill"):
            planned, first = plan(0,strategy)
            self.assertEqual((planned, first), plan(1,strategy))
            self.assertEqual(planned["component_certificate_read"]["missing_predicates"],1)
            admitted, action = plan(1,strategy)
            self.assertEqual(admitted["nominal_calls_to_branch"],1)
            self.assertEqual(action["arguments"]["node_name"],self.node)
            self.assertEqual(action["arguments"]["service_name"],"kubelet")
            denied, action2 = plan(3,strategy,[json.dumps([action["tool"],action["arguments"]],sort_keys=True)])
            self.assertIsNone(action2)
        for remaining in (1,):
            admitted, action = plan(remaining)
            self.assertEqual(admitted["nominal_calls_to_branch"],remaining)
            self.status(action["arguments"]["service_name"],"active (running)")
        self.assertEqual(self.gate(self.evaluate())["decision"],"accept")
        self.assertIsNone(plan(1)[1])

    def test_component_certificate_stops_reading_after_unavailable_observation(self):
        from pydantic import BaseModel
        from types import SimpleNamespace
        from snapshot_read_plan import snapshot_read_plan
        class NodeStatus(BaseModel):
            node_name: str
            service_name: str
        self.status()
        self.node_read()
        self.pod()
        self.append("CheckNodeServiceStatus",{"node_name":self.node,"service_name":"kubelet"},"Connection failed")
        plan, action = snapshot_read_plan(self.evaluate(),"containerd_unavailable@node/"+self.node,
            self.ledger,{"CheckNodeServiceStatus":SimpleNamespace(args_schema=NodeStatus)},(),10,"cdea",
            investigate_competitors=True,include_material_rivals=True)
        self.assertIsNone(action)
        self.assertIsNone(self.gate(self.evaluate())["bounded_certificate"])

    def test_operation_domain_does_not_assume_outside_components_are_running(self):
        self.status()
        self.node_read()
        self.pod()
        self.status("kubelet","active (running)")
        self.append("CheckNodeServiceStatus",{"node_name":self.node,"service_name":"kube-scheduler"},"Connection failed")
        result = self.gate(self.evaluate())
        self.assertEqual(result["decision"],"accept")
        proof = result["bounded_certificate"]
        self.assertEqual(proof["domain"],"captured_runtime_operation_provider_state_predicates")
        self.assertEqual(set(proof["outside_domain_causes"]),{"kube_proxy_unavailable","kube_scheduler_unavailable"})
        self.assertEqual(set(proof["rival_counterwitnesses"]),{"kubelet_unavailable"})
        self.assertEqual(proof["global_exclusion"],"unknown")
        self.status("kube-proxy","inactive (dead)")
        result = self.gate(self.evaluate())
        self.assertEqual(result["decision"],"abstain")
        self.assertIsNone(result["bounded_certificate"])


    def test_advisor_reuses_exact_peer_read_without_opening_free_form_names(self):
        from pydantic import BaseModel
        from advisor_plan import candidate_choices
        from cdea import advice_decision
        class NodeService(BaseModel):
            node_name: str
            service_name: str
        registry={"CheckNodeServiceStatus":SimpleNamespace(args_schema=NodeService)}
        for component,peer in (("containerd","kubelet"),("kubelet","containerd")):
            self.setUp()
            self.status(component)
            self.node_read(component)
            self.pod(component)
            rows=self.evaluate(component)
            self.assertEqual(candidate_choices(rows,self.ledger,registry,0), candidate_choices(rows,self.ledger,registry,1))
            question,checks,refs=candidate_choices(rows,self.ledger,registry,1)
            self.assertEqual(len(checks),1)
            self.assertEqual(checks[0].arguments,{"node_name":self.node,"service_name":peer})
            self.assertEqual(refs,[1])
            plan=advice_decision(question,checks,1)
            self.assertEqual(plan["verified_slots"],[])
            self.assertEqual(plan["quality_priority"]["selected_score"],[1,0,1,1])
            self.assertNotIn("joint_priority",plan)
            self.status(peer,"active (running)")
            self.assertIsNone(candidate_choices(self.evaluate(component),self.ledger,registry,1))
            self.assertEqual(self.gate(self.evaluate(component),component)["decision"],"accept")

    def test_advisor_does_not_retry_unavailable_or_adverse_peer(self):
        from pydantic import BaseModel
        from advisor_plan import candidate_choices
        class NodeService(BaseModel):
            node_name: str
            service_name: str
        registry={"CheckNodeServiceStatus":SimpleNamespace(args_schema=NodeService)}
        for variant in ("unavailable","stopped"):
            self.setUp()
            self.status()
            self.node_read()
            self.pod()
            if variant=="unavailable":
                self.append("CheckNodeServiceStatus",{"node_name":self.node,"service_name":"kubelet"},"Connection failed")
            else:
                self.status("kubelet","inactive (dead)")
            # No certificate read is admitted even with stale previously
            # evaluated rows: the prior-attempt gate is independent.
            from advisor_plan import component_certificate_check
            rows=self.evaluate()
            lead,info=next((c,d) for c,d in rows if c.identity.startswith("containerd_unavailable@"))
            self.assertIsNone(component_certificate_check(lead,info,self.ledger,registry,50))
            self.assertNotEqual(self.gate(rows)["decision"],"accept")


if __name__ == "__main__":
    unittest.main()
