"""Bounded evidence qualification regressions on actual ledger validators."""
import unittest
import test_asrs_workload
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_bounded import graded_decide, bounded_certificate
from asrs_decision import Candidate, Finding, decide
from asrs_workload import PROTOCOL, SELECTOR, PORT
from dataclasses import replace


class BoundedTest(unittest.TestCase):
    def fixture(self, **kwargs):
        f = test_asrs_workload.WorkloadTest()
        f.setUp()
        f.append("pods", f.name, f.running)
        f.owners()
        f.service(**kwargs)
        return f

    def rows(self, fixture, cause):
        return evaluate_snapshot_candidates(fixture.ledger,
            [{"root_cause": cause, "fault_object": "app/app"}], None, {})

    def gate(self, rows, cause, **kwargs):
        return graded_decide(rows, proposed=cause+"@app/app", format_valid=True,
            **(dict(remaining_tools=0, remaining_models=0) | kwargs))

    def test_bound_route_protocol_has_independent_local_counterwitnesses(self):
        rows = self.rows(self.fixture(proto="UDP"), PROTOCOL)
        result = self.gate(rows, PROTOCOL)
        self.assertEqual(result["terminal_status"], "resolved_bounded_local")
        self.assertEqual(result["decision"], "accept")
        self.assertEqual(result["conditions"][PROTOCOL+"@app/app"]["X"], "unknown")
        proof = result["bounded_certificate"]
        self.assertEqual(proof["X_local"], "supported")
        self.assertEqual(set(proof["rival_counterwitnesses"]), {PORT, SELECTOR})
        self.assertEqual(proof["coverage_refs"], [1,2,3,4])
        strict = decide([c for c, _ in rows], scope="snapshot", proposed=PROTOCOL+"@app/app",
                        format_valid=True, remaining_tools=0, remaining_models=0)
        self.assertEqual(strict["decision"], "abstain")

    def test_selector_certificate_requires_positive_agreement_on_other_predicates(self):
        from asrs_workload import SELECTOR, PORT, PROTOCOL
        fixture = self.fixture(selector="application=app", endpoint="")
        result = self.gate(self.rows(fixture, SELECTOR), SELECTOR)
        self.assertEqual(result["terminal_status"], "resolved_bounded_local")
        self.assertEqual(result["conditions"][SELECTOR+"@app/app"]["X"], "unknown")
        proof = result["bounded_certificate"]
        self.assertEqual(set(proof["rival_counterwitnesses"]), {PORT, PROTOCOL})
        self.assertEqual(proof["rival_counterwitnesses"][PROTOCOL]["predicate"],
                         "route_protocol_equals_declared_ready_probe_protocol")
        for kwargs in ({"proto":"UDP"}, {"port":8081}):
            result = self.gate(self.rows(self.fixture(selector="application=app", endpoint="", **kwargs),
                                         SELECTOR), SELECTOR)
            self.assertIsNone(result["bounded_certificate"])
            self.assertNotEqual(result["decision"], "accept")

    def test_selector_local_effect_is_provisional_not_native_accept(self):
        rows = self.rows(self.fixture(selector="application=app",endpoint="",proto="UDP"), SELECTOR)
        result = self.gate(rows, SELECTOR)
        self.assertEqual(result["terminal_status"], "provisionally_resolved")
        self.assertEqual(result["decision"], "abstain")
        self.assertIsNone(result["bounded_certificate"])
        self.assertEqual(result["provisional_candidate"], SELECTOR+"@app/app")
        self.assertEqual(self.gate(rows, SELECTOR, remaining_tools=1, remaining_models=2,
                        next_action={"tool":"example"}, next_action_model_cost=2)["terminal_status"],
                         "need_more_evidence")

    def test_port_listener_absence_not_inferred(self):
        rows = self.rows(self.fixture(port=8081,endpoint="10.0.0.1:8081"), PORT)
        result = self.gate(rows, PORT)
        self.assertEqual(result["terminal_status"], "stalled")
        self.assertIsNone(result["bounded_certificate"])

    def test_positive_cross_scope_rival_blocks_even_bounded_accept(self):
        rows = self.rows(self.fixture(proto="UDP"), PROTOCOL)
        positive = Finding(frozenset({1}))
        rows.append((Candidate("other_cause@app/other", "snapshot", positive,positive,Finding(),Finding()),
                     {"competition_scope_key":["other"],"candidate_source":"draft"}))
        result = self.gate(rows, PROTOCOL)
        self.assertEqual(result["terminal_status"], "stalled")
        self.assertEqual(result["material_rivals"], ["other_cause@app/other"])

    def test_missing_rival_witness_and_wrong_scope_do_not_certify(self):
        lead, info = self.rows(self.fixture(proto="UDP"), PROTOCOL)[0]
        proof = dict(info["bounded_discrimination"])
        proof["rival_counterwitnesses"] = {SELECTOR:proof["rival_counterwitnesses"][SELECTOR]}
        self.assertIsNone(bounded_certificate(lead, dict(info,bounded_discrimination=proof)))
        self.assertIsNone(bounded_certificate(lead, dict(info,competition_scope_key=None)))
        self.assertIsNone(bounded_certificate(lead, dict(info,validator="uncovered")))
        self.assertIsNone(bounded_certificate(replace(lead, linkage=Finding()), info))

    def test_partial_cordon_is_a_contributor_not_an_independent_alternative(self):
        from test_asrs_scheduling_integration import SchedulingIntegrationTest
        from asrs_scheduling import SELECTOR, CORDON, CORDON_TAINT
        f = SchedulingIntegrationTest()
        f.setUp()
        f.pending("0/3 nodes are available: 1 node(s) were unschedulable, "
                  "2 node(s) didn't match Pod's node affinity/selector.")
        f.cluster(f.node("a", "slow"), f.node("b", "slow"),
                  f.node("c", "fast", [CORDON_TAINT+":NoSchedule"]))
        rows = self.rows(f, SELECTOR)
        result = self.gate(rows, SELECTOR)
        self.assertEqual(result["terminal_status"], "provisionally_resolved")
        self.assertEqual(result["decision"], "abstain")
        self.assertEqual(result["conditions"][SELECTOR+"@app/app"]["X"], "unknown")
        self.assertEqual(result["material_rivals"], [])
        relation, = result["contributing_constraints"]
        self.assertEqual(relation["candidate"], CORDON+"@app/app")
        self.assertEqual(relation["blocked_nodes"], ["c"])
        self.assertEqual(relation["unblocked_by_this_constraint"], ["a", "b"])
        self.assertEqual(relation["refs"], [1,2,3])
        self.assertIn("contributing_constraint", {r["state"] for r in result["rival_matrix"]})
        assessment = next(r for r in result["rival_matrix"] if r.get("candidate")==CORDON+"@app/app")
        self.assertEqual(assessment["relation_state"],"contributing")
        self.assertEqual(assessment["stop_obligation"],"certificate_required")
        self.assertIn("open_set_unknown", {r["state"] for r in result["rival_matrix"]})
        self.assertIsNone(result["bounded_certificate"])
        # A different Pod scope cannot borrow this complementary relation.
        changed = [(c, dict(info, competition_scope_key=["other"])) if c.identity.startswith(CORDON+"@")
                   else (c, info) for c, info in rows]
        blocked = self.gate(changed, SELECTOR)
        self.assertEqual(blocked["terminal_status"], "stalled")
        self.assertIn(CORDON+"@app/app", blocked["material_rivals"])

    def test_rival_matrix_retains_positive_scope_evidence_and_open_set(self):
        result = self.gate(self.rows(self.fixture(proto="UDP"), PROTOCOL), PROTOCOL)
        rows = {r["cause"]:r for r in result["rival_matrix"]}
        self.assertEqual(rows[PORT]["state"], "bounded_predicate_discriminated")
        self.assertEqual(rows[SELECTOR]["state"], "bounded_predicate_discriminated")
        self.assertEqual(rows[PORT]["witness"]["refs"], [1,2,3,4])
        self.assertEqual(rows["other"]["state"], "open_set_unknown")
        self.assertEqual(result["conditions"][PROTOCOL+"@app/app"]["X"], "unknown")

    def test_missing_rival_identity_is_recorded_without_plan(self):
        lead, info = self.rows(self.fixture(selector="application=app",endpoint="",proto="UDP"), SELECTOR)[0]
        result = self.gate([(lead, info)], SELECTOR)
        self.assertEqual(set(result["unbound_known_rivals"]), {PORT, PROTOCOL})
        self.assertEqual(result["terminal_status"], "provisionally_resolved")
        self.assertEqual(result["decision"], "abstain")

    def test_actionable_other_scope_same_cause_is_not_discharged_by_local_certificate(self):
        rows = self.rows(self.fixture(proto="UDP"), PROTOCOL)
        other = PORT+"@app/other"
        rows.append((Candidate(other,"snapshot",Finding(),Finding(),Finding(),Finding()),
                     {"competition_scope_key":["other"],"candidate_source":"draft"}))
        report = {"eligible_rivals":[other],"rivals":[],
                  "additional_material_candidates":[{"candidate":other,"cause":PORT,
                      "scope_key":["other"],"state":"unknown_current_read_available"}]}
        result = self.gate(rows,PROTOCOL,remaining_tools=1,remaining_models=2,
                           next_action={"tool":"DescribeResource"},next_action_model_cost=2,
                           competition=report)
        self.assertEqual(result["terminal_status"],"need_more_evidence")
        self.assertEqual(result["decision"],"continue")
        self.assertIsNotNone(result["bounded_certificate"])

    def test_conflicting_evidence_never_provisional_or_accepted(self):
        f = self.fixture(proto="UDP")
        f.service(proto="TCP")
        result = self.gate(self.rows(f, PROTOCOL), PROTOCOL)
        self.assertEqual(result["terminal_status"], "stalled")
        self.assertEqual(result["decision"], "abstain")


    def test_placement_certificate_discriminates_finite_captured_predicate_domain(self):
        from test_asrs_scheduling_integration import SchedulingIntegrationTest
        from asrs_scheduling import SELECTOR, TAINT, CORDON, CORDON_TAINT, CAUSES
        for cause in (SELECTOR, TAINT, CORDON):
            with self.subTest(cause=cause):
                f = SchedulingIntegrationTest()
                f.setUp()
                if cause == SELECTOR:
                    f.pending("0/2 nodes are available: 2 node(s) didn't match Pod's node affinity/selector.")
                    f.cluster(f.node("a","slow"),f.node("b","slow"))
                elif cause == TAINT:
                    f.pending("0/2 nodes are available: 2 node(s) had untolerated taint {compute: reserved}.",selector="<none>")
                    f.cluster(f.node("a","fast",["compute=reserved:NoSchedule"]),
                              f.node("b","fast",["compute=reserved:NoSchedule"]))
                else:
                    f.pending("0/2 nodes are available: 2 node(s) were unschedulable.",selector="<none>")
                    f.cluster(f.node("a","fast",[CORDON_TAINT+":NoSchedule"]),
                              f.node("b","fast",[CORDON_TAINT+":NoSchedule"]))
                rows = self.rows(f,cause)
                result = self.gate(rows,cause)
                self.assertEqual(result["decision"],"accept")
                cert = result["bounded_certificate"]
                self.assertEqual(cert["domain"],"captured_effective_selector_taint_cordon_predicates")
                self.assertEqual(cert["lead_blocked_nodes"],["a","b"])
                self.assertEqual(set(cert["outside_domain_causes"]),CAUSES-{SELECTOR,TAINT,CORDON})
                self.assertEqual(result["conditions"][cause+"@app/app"]["X"],"unknown")
                self.assertEqual(cert["global_exclusion"],"unknown")
                self.assertEqual(set(cert["rival_counterwitnesses"]),{SELECTOR,TAINT,CORDON}-{cause})
                strict = decide([c for c,_ in rows],scope="snapshot",proposed=cause+"@app/app",
                                format_valid=True,remaining_tools=0,remaining_models=0)
                self.assertEqual(strict["decision"],"abstain")

    def test_partial_cordon_only_allowed_with_independently_full_lead_blocking_set(self):
        from test_asrs_scheduling_integration import SchedulingIntegrationTest
        from asrs_scheduling import SELECTOR, CORDON, CORDON_TAINT
        for pool, accepted in (("fast",False),("slow",True)):
            f = SchedulingIntegrationTest()
            f.setUp()
            f.pending("0/3 nodes are available: 1 node(s) were unschedulable, "
                      "2 node(s) didn't match Pod's node affinity/selector.")
            f.cluster(f.node("a","slow"),f.node("b","slow"),
                      f.node("c",pool,[CORDON_TAINT+":NoSchedule"]))
            result = self.gate(self.rows(f,SELECTOR),SELECTOR)
            self.assertEqual(result["decision"]=="accept",accepted)
            if accepted:
                cert = result["bounded_certificate"]
                self.assertEqual(cert["lead_blocked_nodes"],["a","b","c"])
                self.assertEqual(cert["rival_counterwitnesses"][CORDON]["clear_nodes"],["a","b"])
            else:
                self.assertIsNone(result["bounded_certificate"])

    def test_placement_certificate_not_created_from_event_omission_or_partial_predicate(self):
        from test_asrs_scheduling_integration import SchedulingIntegrationTest
        from asrs_scheduling import SELECTOR, TAINT, CPU
        f = SchedulingIntegrationTest()
        f.setUp()
        f.pending("0/2 nodes are available: 2 node(s) didn't match Pod's node affinity/selector.")
        f.cluster(f.node("a","slow",["compute=reserved:NoSchedule"]),f.node("b","slow"))
        result = self.gate(self.rows(f,SELECTOR),SELECTOR)
        self.assertIsNone(result["bounded_certificate"])
        self.assertEqual(result["decision"],"abstain")
        f.setUp()
        f.pending("0/2 nodes are available: 2 Insufficient cpu.",selector="<none>",
                  requests="    Requests:\n      cpu: 5\n")
        f.cluster(f.node("a","fast"),f.node("b","fast"))
        result = self.gate(self.rows(f,CPU),CPU)
        self.assertEqual(result["conditions"][CPU+"@app/app"]["L"],"supported")
        self.assertEqual(result["bounded_certificate"]["domain"],"captured_absolute_capacity_and_placement_predicates")
        self.assertEqual(result["decision"],"accept")

    def test_absolute_capacity_both_dimensions_and_partial_cordon(self):
        from test_asrs_scheduling_integration import SchedulingIntegrationTest
        from asrs_scheduling import CPU, MEMORY, CORDON, CORDON_TAINT, SELECTOR, TAINT, CAUSES
        for cause, resource, request, cap in ((CPU,"cpu","12","8"),(MEMORY,"memory","12Gi","8Gi")):
            with self.subTest(cause=cause):
                f = SchedulingIntegrationTest()
                f.setUp()
                f.pending("0/3 nodes are available: 1 node(s) were unschedulable, 2 Insufficient "+resource+".",
                          selector="<none>",requests="    Requests:\n      "+resource+": "+request+"\n")
                def node(name, taints=()):
                    return dict(f.node(name,"fast",taints),allocatable={resource:cap})
                f.cluster(node("a"),node("b"),node("c",[CORDON_TAINT+":NoSchedule"]))
                rows = self.rows(f,cause)
                result = self.gate(rows,cause)
                self.assertEqual(result["decision"],"accept")
                cert = result["bounded_certificate"]
                self.assertEqual(cert["lead_blocked_nodes"],["a","b","c"])
                self.assertEqual(cert["rival_counterwitnesses"][CORDON]["clear_nodes"],["a","b"])
                self.assertEqual(set(cert["outside_domain_causes"]),CAUSES-{cause,CORDON,SELECTOR,TAINT})
                self.assertEqual(cert["global_exclusion"],"unknown")
                strict = decide([c for c,_ in rows],scope="snapshot",proposed=cause+"@app/app",
                                format_valid=True,remaining_tools=0,remaining_models=0)
                self.assertEqual(strict["decision"],"abstain")
                lead, info = rows[0]
                detail = dict(info["capacity_discrimination"],allocatable={"a":cap,"b":cap,"c":"999999999999999"})
                self.assertIsNone(bounded_certificate(lead,dict(info,capacity_discrimination=detail)))

    def test_absolute_capacity_requires_every_node_and_clear_config(self):
        from test_asrs_scheduling_integration import SchedulingIntegrationTest
        from asrs_scheduling import CPU, CORDON_TAINT
        for variant in ("capable_cordoned_node","unknown_capacity","selector_blocks","taint_blocks"):
            with self.subTest(variant=variant):
                f = SchedulingIntegrationTest()
                f.setUp()
                f.pending("0/3 nodes are available: 1 node(s) were unschedulable, 2 Insufficient cpu.",
                    selector="pool=fast" if variant=="selector_blocks" else "<none>",
                    requests="    Requests:\n      cpu: 12\n")
                a = f.node("a","slow",["compute=reserved:NoSchedule"] if variant=="taint_blocks" else (),cpu="8")
                b = f.node("b","fast",cpu="8")
                c = f.node("c","fast",[CORDON_TAINT+":NoSchedule"],cpu="16" if variant=="capable_cordoned_node" else "8")
                if variant=="unknown_capacity":
                    c["allocatable"]={}
                f.cluster(a,b,c)
                result=self.gate(self.rows(f,CPU),CPU)
                self.assertNotEqual(result["decision"],"accept")
                self.assertIsNone(result["bounded_certificate"])

    def test_remaining_balance_alone_not_absolute_capacity_certificate(self):
        from test_asrs_scheduling_integration import SchedulingIntegrationTest
        from asrs_scheduling import CPU
        f=SchedulingIntegrationTest()
        f.setUp()
        f.pending("0/2 nodes are available: 2 Insufficient cpu.",selector="<none>",
                  requests="    Requests:\n      cpu: 3\n")
        f.cluster(f.node("a","fast"),f.node("b","fast"))
        for n in ("a","b"):
            f.describe("nodes",n,f"Name: {n}\nLabels: pool=fast\n        zone=east\nTaints: <none>\nUnschedulable: false\nAllocatable:\n  cpu: 4\nAllocated resources:\n  Resource Requests Limits\n  cpu 2 (50%) 0 (0%)\nEvents: <none>\n")
        result=self.gate(self.rows(f,CPU),CPU)
        self.assertEqual(result["conditions"][CPU+"@app/app"]["L"],"supported")
        self.assertIsNone(result["bounded_certificate"])
        self.assertEqual(result["decision"],"abstain")



    def observable_startup(self, extra=""):
        from asrs_workload import DNS
        f = test_asrs_workload.WorkloadTest()
        f.setUp()
        f.append("pods", f.name, f.waiting("dial tcp: lookup registry.example.net on 127.0.0.53:53: no such host", extra))
        f.owners()
        return self.rows(f, DNS), DNS

    def test_observable_accepts_bound_positive_local_effect_without_certificate(self):
        rows, cause = self.observable_startup()
        old = self.gate(rows, cause)
        new = self.gate(rows, cause, observable=True)
        self.assertEqual(old["decision"], "abstain")
        self.assertEqual(new["decision"], "accept")
        self.assertEqual(new["terminal_status"], "resolved_observable_local")
        self.assertEqual(new["conditions"], old["conditions"])
        self.assertEqual(new["conditions"][cause+"@app/app"]["X"], "unknown")
        self.assertTrue(new["observable_competition"]["open_set_retained"])
        from asrs_stop import choose, Action
        self.assertEqual(choose(new,remaining_tools=0,remaining_models=1,draft_fresh=True).action,Action.REVIEW)
        self.assertEqual(choose(new,remaining_tools=0,remaining_models=1,draft_fresh=True,review_state="rejected").action,Action.ABSTAIN)

    def test_observable_does_not_accept_unverified_mechanism_or_scope(self):
        rows, cause = self.observable_startup()
        lead, info = rows[0]
        for changed, detail in ((replace(lead,linkage=Finding()),info),
                                (lead,dict(info,competition_scope_key=None)),
                                (replace(lead,exclusion=Finding(negative=frozenset({1}))),info)):
            self.assertNotEqual(self.gate([(changed,detail)]+rows[1:],cause,observable=True)["decision"],"accept")

    def test_observable_retains_material_warning_and_partial_positive_rival(self):
        rows, cause = self.observable_startup(
            "Warning FailedToRetrieveImagePullSecret 4s kubelet Unable to retrieve some image pull secrets (missing)\\n".replace("\\n","\n"))
        self.assertNotEqual(self.gate(rows,cause,observable=True)["decision"],"accept")
        rows, cause = self.observable_startup()
        u,p = Finding(),Finding(frozenset({1}))
        rows.append((Candidate("rival@app/other","snapshot",u,p,u,u),{}))
        self.assertNotEqual(self.gate(rows,cause,observable=True)["decision"],"accept")
        rows[-1] = (Candidate("rival@app/other","snapshot",u,u,u,u),{"candidate_source":"draft"})
        self.assertEqual(self.gate(rows,cause,observable=True)["decision"],"accept")

    def test_observable_budget_or_available_read_does_not_waive_pending_test(self):
        rows, cause = self.observable_startup()
        self.assertEqual(self.gate(rows,cause,observable=True,remaining_tools=1,remaining_models=2,
            next_action={"tool":"example"},next_action_model_cost=2)["decision"],"continue")
        self.assertNotEqual(self.gate(rows,cause,observable=True,
            next_action={"tool":"example"},next_action_model_cost=2)["decision"],"accept")
        report={"rivals":[{"candidate":"other@app/app","state":"unknown_budget_blocked"}]}
        self.assertNotEqual(self.gate(rows,cause,observable=True,competition=report)["decision"],"accept")

if __name__ == "__main__":
    unittest.main()
