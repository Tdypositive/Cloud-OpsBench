"""Scope, admission and evidence boundaries for strict rival investigation."""
import unittest
from types import SimpleNamespace

from pydantic import BaseModel

from asrs_competition_plan import competition_gaps
from asrs_decision import Candidate, Finding, decide
from snapshot_read_plan import snapshot_read_plan


class Describe(BaseModel):
    namespace: str
    resource_type: str
    name: str


class CompetitionPlanTest(unittest.TestCase):
    def setUp(self):
        self.registry = {"DescribeResource": SimpleNamespace(args_schema=Describe)}
        self.ledger = SimpleNamespace(namespace="demo",
            entries=[{"step": 1, "tool": "ReadInventory", "args": {}, "status": "observed"}],
            steps=[SimpleNamespace(action_input={}, observation="node-a node-b node-c")])
        self.scope = ["captured_pending_pod_placement", "demo", "app/app"]
        self.positive = Finding(frozenset({1}))
        self.negative = Finding(negative=frozenset({1}))
        self.unknown = Finding()
        self.lead = Candidate("lead@app/app", "snapshot", self.positive,
                              self.positive, self.positive, self.unknown)
        self.lead_info = {"competition_scope_key": self.scope,
                          "known_rival_causes": ["rival"], "coverage": "unverified",
                          "coverage_limits": ["attempt_scope_unverified"]}

    def offer(self, name="node-a", basis=1):
        return {"tool": "DescribeResource", "arguments": {"namespace": "demo",
                "resource_type": "nodes", "name": name}, "basis": basis,
                "supports": "The node corroborates the rival mechanism.",
                "challenges": "The node does not corroborate the rival mechanism."}

    def row(self, *, cause="rival", scope=None, mechanism=None, linkage=None, checks=None, together=False):
        rival = Candidate(cause + "@app/app", "snapshot", self.positive,
                          self.unknown if mechanism is None else mechanism,
                          self.unknown if linkage is None else linkage, self.negative)
        return rival, {"competition_scope_key": self.scope if scope is None else scope,
                       "next_checks": [self.offer()] if checks is None else checks,
                       "all_next_checks_required": together}

    def plan(self, rows, remaining=2, strategy="cdea", enabled=True, attempted=()):
        return snapshot_read_plan([(self.lead, self.lead_info), *rows], self.lead.identity,
                                  self.ledger, self.registry, attempted, remaining, strategy,
                                  investigate_competitors=enabled)

    def test_investigate_bound_rival_even_when_its_own_exclusion_is_refuted(self):
        for strategy in ("cdea", "direct_fill"):
            plan, wire = self.plan([self.row()], strategy=strategy)
            self.assertEqual(wire["arguments"]["name"], "node-a")
            self.assertEqual(plan["competition_gaps"]["eligible_rivals"], ["rival@app/app"])
            self.assertEqual(plan["read_goal_scope"], "known_rival_investigation_not_exclusion_proof")
            self.assertEqual(plan["verified_slots"], [])
            self.assertFalse(plan["competition_gaps"]["coverage_read_available"])
            self.assertFalse(plan["lead_batch_admitted"])
            gate = decide([self.lead, self.row()[0]], scope="snapshot", proposed=self.lead.identity,
                          format_valid=True, remaining_tools=2, remaining_models=2, next_action=wire)
            self.assertEqual(gate["decision"], "continue")
            self.assertEqual(gate["conditions"][self.lead.identity]["X"], "unknown")

    def test_scope_mismatch_and_unlisted_rival_are_not_planned(self):
        for rows in ([self.row(scope=["other", "demo", "app/app"])],
                     [self.row(cause="unlisted")]):
            plan, wire = self.plan(rows)
            self.assertIsNone(wire)
            self.assertEqual(plan["competition_gaps"]["rivals"][0]["state"], "not_bound")

    def test_joint_batch_and_bad_anchor(self):
        for checks, state, budget in (([self.offer(), self.offer("node-b")], "unknown_current_read_available", 0),
                                     ([self.offer(), self.offer("node-b", 99)], "unknown_no_admitted_batch", 2)):
            plan, wire = self.plan([self.row(checks=checks, together=True)], remaining=budget)
            self.assertEqual(wire is not None, state == "unknown_current_read_available")
            self.assertEqual(plan["competition_gaps"]["rivals"][0]["state"], state)

    def test_local_refutation_not_a_coverage_certificate(self):
        plan, wire = self.plan([self.row(mechanism=self.negative)])
        self.assertIsNone(wire)
        self.assertEqual(plan["competition_gaps"]["rivals"][0]["state"], "locally_refuted_not_global_exclusion")
        gate = decide([self.lead, self.row(mechanism=self.negative)[0]], scope="snapshot",
                      proposed=self.lead.identity, format_valid=True, remaining_tools=2, remaining_models=2)
        self.assertEqual(gate["decision"], "abstain")
        self.assertEqual(gate["conditions"][self.lead.identity]["X"], "unknown")

    def test_capture_context_offer_is_strict_only_and_does_not_certify_x(self):
        candidate, details = self.row(checks=[])
        details["competition_next_checks"] = [self.offer()]
        plan, wire = self.plan([(candidate, details)])
        self.assertIsNotNone(wire)
        self.assertEqual(plan["candidate_read_sets"][0]["read_scope"], "capture_context_only")
        self.assertFalse(plan["competition_gaps"]["coverage_read_available"])
        self.assertIsNone(self.plan([(candidate, details)], enabled=False)[1])
        details.pop("competition_next_checks")
        details["capture_counterwitness"] = {"kind": "capture_presence", "refs": [1], "limit": "not_attempt_bound"}
        plan, wire = self.plan([(candidate, details)])
        self.assertIsNone(wire)
        self.assertEqual(plan["competition_gaps"]["rivals"][0]["state"], "unknown_capture_counterwitness_only")
        self.assertEqual(self.lead.conditions["X"], "unknown")

    def test_local_batch_precedes_capture_context_offer(self):
        candidate, details = self.row(checks=[self.offer("node-b")])
        details["competition_next_checks"] = [self.offer("node-a")]
        plan, wire = self.plan([(candidate, details)])
        self.assertEqual(wire["arguments"]["name"], "node-b")
        self.assertEqual(plan["candidate_read_sets"][0]["read_scope"], "local_condition")

    def test_disabled_policy_preserves_original_read_boundary(self):
        plan, wire = self.plan([self.row()], enabled=False)
        self.assertIsNone(wire)
        self.assertNotIn("competition_gaps", plan)

    def test_graded_material_rival_can_be_investigated_without_equating_scopes(self):
        row = self.row(cause="other_family", scope=["other", "demo", "app/app"], mechanism=self.positive)
        evaluated = [(self.lead, self.lead_info), row]
        old, wire = self.plan([row])
        self.assertIsNone(wire)
        plan, wire = snapshot_read_plan(evaluated, self.lead.identity, self.ledger,
                                  self.registry, (), 2, "cdea",
                                  investigate_competitors=True, include_material_rivals=True)
        self.assertEqual(wire["arguments"]["name"], "node-a")
        extra = plan["competition_gaps"]["additional_material_candidates"]
        self.assertEqual(extra[0]["scope_key"], ["other", "demo", "app/app"])
        self.assertEqual(extra[0]["state"], "unknown_current_read_available")
        self.assertEqual(plan["verified_slots"], [])

    def test_graded_condition_batch_precedes_capture_only_context(self):
        self.lead_info["known_rival_causes"] = ["rival", "context"]
        local = self.row(checks=[self.offer("node-b")])
        capture = self.row(cause="context", checks=[])
        capture[1]["competition_next_checks"] = [self.offer("node-a")]
        evaluated = [(self.lead, self.lead_info), local, capture]
        for strategy in ("cdea", "direct_fill"):
            plan, wire = snapshot_read_plan(evaluated, self.lead.identity, self.ledger,
                self.registry, (), 2, strategy, investigate_competitors=True, include_material_rivals=True,
                include_capture_context=True)
            self.assertEqual(wire["arguments"]["name"], "node-b")
            self.assertEqual(plan["competition_gaps"]["deferred_capture_rivals"], ["context@app/app"])
            self.assertEqual(plan["competition_gaps"]["eligible_rivals"], ["rival@app/app"])

    def test_graded_only_context_batch_respects_admission_and_old_policy(self):
        row = self.row(checks=[])
        row[1]["graded_competition_next_checks"] = [self.offer("node-a"),self.offer("node-b")]
        row[1]["graded_competition_all_required"] = True
        self.assertIsNone(self.plan([row])[1])
        for budget in (1,2):
            plan,wire = snapshot_read_plan([(self.lead,self.lead_info),row],self.lead.identity,
                self.ledger,self.registry,(),budget,"cdea",investigate_competitors=True,
                include_material_rivals=True, include_capture_context=True)
            self.assertIsNotNone(wire)
            self.assertEqual(plan["competition_gaps"]["rivals"][0]["nominal_reads_to_batch"],2)
            self.assertEqual(plan["verified_slots"],[])

    def test_unresolved_draft_with_anchored_check_enters_graded_pool(self):
        row = self.row(cause="other_family",scope=["different"],checks=[self.offer()])
        row[1]["candidate_source"]="draft"
        self.assertIsNone(self.plan([row])[1])
        plan,wire = snapshot_read_plan([(self.lead,self.lead_info),row],self.lead.identity,
            self.ledger,self.registry,(),2,"cdea",investigate_competitors=True,
            include_material_rivals=True)
        self.assertIsNotNone(wire)
        self.assertEqual(plan["competition_gaps"]["additional_material_candidates"][0]["read_scope"],
                         "draft_candidate_discriminating_check")
        self.assertEqual(plan["verified_slots"],[])

    def test_capture_context_is_not_default_stop_goal(self):
        row = self.row(checks=[])
        row[1]["graded_competition_next_checks"] = [self.offer()]
        row[1]["quota_capture_context"] = {"state":"inventory_unavailable"}
        for budget, audit, expected, state in (
            (0,True,True,"unknown_current_read_available"),
            (2,False,False,"unknown_capture_context_no_stop_effect"),
            (2,True,True,"unknown_current_read_available")):
            plan,wire = snapshot_read_plan([(self.lead,self.lead_info),row],self.lead.identity,
                self.ledger,self.registry,(),budget,"cdea",investigate_competitors=True,
                include_material_rivals=True,include_capture_context=audit)
            self.assertEqual(wire is not None,expected)
            record=plan["competition_gaps"]["rivals"][0]
            self.assertEqual(record["state"],state)
            self.assertEqual(record["minimum_reads_to_witness"],2)
            self.assertFalse(record["potential_stop_effect"])

    def test_native_material_only_defers_identity_only_known_and_draft_rivals(self):
        known = self.row()
        draft = self.row(cause="other_family", scope=["other"])
        draft[1]["candidate_source"] = "draft"
        evaluated = [(self.lead, self.lead_info), known, draft]
        legacy, wire = snapshot_read_plan(evaluated,self.lead.identity,self.ledger,self.registry,
            (),2,"cdea",investigate_competitors=True,include_material_rivals=True,multi_candidate=True)
        self.assertIsNotNone(wire)
        for strategy in ("cdea","direct_fill"):
            plan, wire = snapshot_read_plan(evaluated,self.lead.identity,self.ledger,self.registry,
                (),2,strategy,investigate_competitors=True,include_material_rivals=True,
                multi_candidate=True,material_only=True)
            self.assertIsNone(wire)
            report = plan["competition_gaps"]
            self.assertEqual(report["rivals"][0]["state"],"unknown_no_material_indication")
            self.assertEqual(report["additional_material_candidates"],[])
            self.assertEqual(report["eligible_rivals"],[])
            self.assertEqual(known[0].conditions["M"],"unknown")
            self.assertEqual(self.lead.conditions["X"],"unknown")

    def test_native_material_only_preserves_positive_or_explicit_indications(self):
        for row in (self.row(mechanism=self.positive),self.row(linkage=self.positive),
                    self.row(cause="other_family",scope=["other"])):
            if row[0].identity.startswith("other_family"):
                row[1]["material_observation"] = True
            report = competition_gaps([(self.lead,self.lead_info),row],self.lead.identity,
                self.ledger,self.registry,(),2,include_material=True,material_only=True)
            self.assertIn(row[0].identity,report["eligible_rivals"])

    def test_native_material_only_keeps_conflict_and_unresolved_local_gate(self):
        from dataclasses import replace
        from asrs_bounded import graded_decide
        row = self.row(mechanism=Finding(source_conflicts=frozenset({1})))
        evaluated = [(self.lead,self.lead_info),row]
        report = competition_gaps(evaluated,self.lead.identity,self.ledger,self.registry,
            (),2,include_material=True,material_only=True)
        self.assertEqual(report["rivals"][0]["state"],"conflicting_evidence")
        self.assertNotEqual(graded_decide(evaluated,proposed=self.lead.identity,format_valid=True,
            remaining_tools=2,remaining_models=2,competition=report,observable=True)["decision"],"accept")
        incomplete=replace(self.lead,mechanism=Finding())
        report=competition_gaps([(incomplete,self.lead_info),self.row()],incomplete.identity,
            self.ledger,self.registry,(),2,include_material=True,material_only=True)
        self.assertFalse(report["active"])
        self.assertNotEqual(graded_decide([(incomplete,self.lead_info)],proposed=incomplete.identity,
            format_valid=True,remaining_tools=2,remaining_models=2,competition=report,
            observable=True)["decision"],"accept")

    def test_attempted_reads_do_not_reenter_pool(self):
        plan, wire = self.plan([self.row()])
        plan, wire = self.plan([self.row()], attempted={plan["selected"]})
        self.assertIsNone(wire)
        self.assertEqual(plan["competition_gaps"]["rivals"][0]["state"], "unknown_no_admitted_batch")


    def test_linked_but_mechanism_unknown_cross_scope_rival_is_reachable(self):
        row=self.row(cause="other_family",scope=["other"],linkage=self.positive)
        self.assertIsNone(self.plan([row])[1])
        for strategy in ("cdea","direct_fill"):
            plan,wire=snapshot_read_plan([(self.lead,self.lead_info),row],self.lead.identity,
                self.ledger,self.registry,(),1,strategy,investigate_competitors=True,
                include_material_rivals=True,multi_candidate=True)
            self.assertEqual(wire["arguments"]["name"],"node-a")
            self.assertEqual(plan["competition_gaps"]["additional_material_candidates"][0]["state"],
                             "unknown_current_read_available")
            self.assertEqual(plan["verified_slots"],[])

    def test_graded_rival_identity_discovery_not_binding_proof(self):
        from dataclasses import replace
        for cause,scope in (("rival",self.scope),("other_family",["other"])):
            c,info=self.row(cause=cause,scope=scope,checks=[])
            c=replace(c,binding=self.unknown)
            info.update(candidate_source="draft",graded_binding_next_checks=[self.offer()],
                        graded_binding_obligations=["B"])
            self.assertIsNone(self.plan([(c,info)])[1])
            for budget,basis in ((0,1),(1,99),(1,1)):
                info["graded_binding_next_checks"]=[self.offer(basis=basis)]
                plan,wire=snapshot_read_plan([(self.lead,self.lead_info),(c,info)],self.lead.identity,
                    self.ledger,self.registry,(),budget,"cdea",investigate_competitors=True,
                    include_material_rivals=True,multi_candidate=True)
                self.assertEqual(wire is not None,basis==1)
                if wire:
                    self.assertEqual(plan["candidate_read_sets"][0]["read_scope"],"identity_discovery")
                    self.assertEqual(plan["candidate_read_sets"][0]["condition_targets"],["B"])
                    self.assertEqual(c.conditions["B"],"unknown")
                    self.assertEqual(plan["verified_slots"],[])


    def test_joint_priority_in_actual_graded_planner_only_for_blocking_rival(self):
        row=self.row(cause="other_family",scope=["other"],linkage=self.positive)
        row[1]["next_check_obligations"]=["M"]
        for strategy in ("cdea","direct_fill"):
            plan,wire=snapshot_read_plan([(self.lead,self.lead_info),row],self.lead.identity,
                self.ledger,self.registry,(),2,strategy,investigate_competitors=True,
                include_material_rivals=True,multi_candidate=True)
            self.assertEqual(wire["arguments"]["name"],"node-a")
            self.assertEqual(plan["joint_priority"]["selected_score"][0],1)
            self.assertEqual(plan["verified_slots"],[])
        row[1]["next_check_obligations"]=[]
        plan,wire=snapshot_read_plan([(self.lead,self.lead_info),row],self.lead.identity,
            self.ledger,self.registry,(),2,"cdea",investigate_competitors=True,
            include_material_rivals=True,multi_candidate=True)
        self.assertNotIn("joint_priority",plan)

    def test_unbound_lead_family_does_not_hide_anchored_graded_rivals(self):
        from asrs_bounded import graded_decide
        for lead_info in ({}, {"competition_scope_key": self.scope},
                          {"known_rival_causes": ["other_family"]}):
            for strategy in ("cdea", "direct_fill"):
                for material in (True, False):
                    with self.subTest(lead_info=lead_info, strategy=strategy, material=material):
                        row = self.row(cause="other_family", scope=["other"],
                                       mechanism=self.positive if material else self.unknown)
                        if not material:
                            row[1]["candidate_source"] = "draft"
                        evaluated = [(self.lead, lead_info), row]
                        strict, wire = snapshot_read_plan(evaluated, self.lead.identity,
                            self.ledger, self.registry, (), 2, strategy,
                            investigate_competitors=True)
                        self.assertIsNone(wire)
                        self.assertEqual(strict["competition_gaps"]["reason"], "no_bound_competitor_family")
                        plan, wire = snapshot_read_plan(evaluated, self.lead.identity,
                            self.ledger, self.registry, (), 2, strategy,
                            investigate_competitors=True, include_material_rivals=True,
                            multi_candidate=True)
                        self.assertEqual(wire["arguments"]["name"], "node-a")
                        self.assertEqual(plan["competition_gaps"]["reason"],
                                         "material_rival_read_available_without_bound_family")
                        self.assertEqual(plan["competition_gaps"]["rivals"], [])
                        self.assertFalse(plan["competition_gaps"]["coverage_read_available"])
                        self.assertEqual(plan["verified_slots"], [])
                        gate = graded_decide(evaluated, proposed=self.lead.identity,
                            format_valid=True, remaining_tools=2, remaining_models=2,
                            next_action=wire, next_action_model_cost=2,
                            competition=plan["competition_gaps"])
                        self.assertEqual(gate["decision"], "continue")
                        self.assertEqual(gate["conditions"][self.lead.identity]["X"], "unknown")

    def test_unbound_family_recovery_preserves_admission_at_zero(self):
        for budget, basis, material, expected in (
            (0, 1, True, True), (1, 99, True, False),
            (1, 1, False, False), (1, 1, True, True)):
            row = self.row(cause="other_family", scope=["other"],
                           mechanism=self.positive if material else self.unknown,
                           checks=[self.offer(basis=basis)])
            evaluated = [(self.lead, {}), row]
            plan, wire = snapshot_read_plan(evaluated, self.lead.identity,
                self.ledger, self.registry, (), budget, "cdea",
                investigate_competitors=True, include_material_rivals=True,
                multi_candidate=True)
            self.assertEqual(wire is not None, expected)
            self.assertEqual(plan["verified_slots"], [])
            if expected:
                retry, wire = snapshot_read_plan(evaluated, self.lead.identity,
                    self.ledger, self.registry, {plan["selected"]}, budget, "cdea",
                    investigate_competitors=True, include_material_rivals=True,
                    multi_candidate=True)
                self.assertIsNone(wire)
                self.assertEqual(retry["competition_gaps"]["reason"], "no_bound_competitor_family")

    def test_partial_bound_lead_admits_material_rival_not_draft_only(self):
        from dataclasses import replace
        from asrs_bounded import graded_decide
        lead=replace(self.lead,mechanism=self.unknown,linkage=self.unknown)
        positive=self.row(cause="observed_alternative",mechanism=self.positive)
        positive[1]["next_check_obligations"]=["L"]
        draft=self.row(cause="draft_only",checks=[self.offer("node-b")])
        draft[1]["candidate_source"]="draft"
        evaluated=[(lead,self.lead_info),positive,draft]
        for strategy in ("cdea","direct_fill"):
            plan,wire=snapshot_read_plan(evaluated,lead.identity,self.ledger,self.registry,
                (),2,strategy,investigate_competitors=True,include_material_rivals=True,
                multi_candidate=True,material_only=True)
            report=plan["competition_gaps"]
            self.assertFalse(report["active"])
            self.assertTrue(report["partial_lead_assessment"])
            self.assertEqual(report["eligible_rivals"],[positive[0].identity])
            self.assertEqual(wire["arguments"]["name"],"node-a")
            self.assertEqual(plan["partial_lead_material_read"]["rival_candidates"],[positive[0].identity])
            self.assertEqual(plan["verified_slots"],[])
            gate=graded_decide(evaluated,proposed=lead.identity,format_valid=True,
                remaining_tools=2,remaining_models=3,next_action=wire,next_action_model_cost=2,
                competition=report,observable=True)
            self.assertEqual(gate["decision"],"continue")
            self.assertEqual(gate["conditions"][lead.identity]["M"],"unknown")
            self.assertEqual(gate["conditions"][lead.identity]["X"],"unknown")

    def test_partial_competition_keeps_both_candidates_and_rejects_invalid_reads(self):
        from dataclasses import replace
        lead=replace(self.lead,mechanism=self.unknown,linkage=self.unknown)
        detail=dict(self.lead_info,next_checks=[self.offer("node-b")],next_check_obligations=["M"])
        good=self.row(cause="observed_alternative",mechanism=self.positive)
        bad=self.row(cause="bad_anchor",mechanism=self.positive,checks=[self.offer(basis=99)])
        for budget in (0,1,2):
            plan,wire=snapshot_read_plan([(lead,detail),good,bad],lead.identity,self.ledger,self.registry,
                (),budget,"cdea",investigate_competitors=True,include_material_rivals=True,
                multi_candidate=True,material_only=True)
            self.assertNotIn(bad[0].identity,plan["competition_gaps"]["eligible_rivals"])
            self.assertIsNotNone(wire)
            self.assertEqual({g["candidate"] for g in plan["candidate_read_sets"] if g["batch_admitted"]},
                             {lead.identity, good[0].identity})
            if budget == 0:
                reference = (plan,wire)
            else:
                self.assertEqual((plan,wire), reference)
        plan,wire=snapshot_read_plan([(lead,self.lead_info),good],lead.identity,self.ledger,self.registry,
            (),1,"cdea",investigate_competitors=True,include_material_rivals=True,
            multi_candidate=True,material_only=True)
        retry,wire=snapshot_read_plan([(lead,self.lead_info),good],lead.identity,self.ledger,self.registry,
            {plan["selected"]},1,"cdea",investigate_competitors=True,include_material_rivals=True,
            multi_candidate=True,material_only=True)
        self.assertIsNone(wire)
        self.assertEqual(retry["competition_gaps"]["eligible_rivals"],[])

    def test_partial_assessment_requires_bound_nonconflicting_lead(self):
        from dataclasses import replace
        for lead in (replace(self.lead,binding=self.unknown,mechanism=self.unknown),
                     replace(self.lead,mechanism=self.negative),
                     replace(self.lead,mechanism=Finding(source_conflicts=frozenset({1})))):
            report=competition_gaps([(lead,self.lead_info),self.row(mechanism=self.positive)],
                lead.identity,self.ledger,self.registry,(),2,include_material=True,material_only=True)
            self.assertFalse(report["active"])
            self.assertFalse(report.get("partial_lead_assessment",False))



if __name__ == "__main__":
    unittest.main()
