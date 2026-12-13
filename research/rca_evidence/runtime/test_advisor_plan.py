"""Observation-bound Advisor planning contracts."""
import unittest
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import BaseModel

from advisor_plan import candidate_choices, current_choices, validator_advice, merge_discovery
from cdea_actions import Check
from cdea import advice_decision
from cdea_advisor import CDEAAdvisor
from evidence_ledger import EvidenceLedger


class Describe(BaseModel):
    namespace: str
    resource_type: str
    name: str


@dataclass
class State:
    metadata: dict
    history: list
    current_step: int = 1


class AdvisorPlanTest(unittest.TestCase):
    def setUp(self):
        self.registry = {"DescribeResource": SimpleNamespace(args_schema=Describe)}
        self.step = SimpleNamespace(step_id=1, action_type="tool", action_name="ReadInventory",
                                    action_input={}, observation="pod-a pod-b pod-c", error=None)
        self.ledger = EvidenceLedger("demo")
        self.ledger.append(self.step)
        self.candidate = SimpleNamespace(scope="snapshot",
                                         conditions={k: "unknown" for k in "BMLX"})

    def offer(self, name, basis=1):
        return {"tool": "DescribeResource", "arguments": {"namespace": "demo",
                "resource_type": "pod", "name": name}, "basis": basis,
                "supports": "The described object supports this candidate.",
                "challenges": "The described object challenges this candidate."}

    def row(self, names, together=True):
        return self.candidate, {"next_checks": [self.offer(n) if isinstance(n, str) else n for n in names],
                                "all_next_checks_required": together}

    def choices(self, rows, remaining=3):
        return candidate_choices(rows, self.ledger, self.registry, remaining)

    def test_joint_and_singleton_goals_create_real_distance_difference(self):
        question, checks, refs = self.choices([self.row(["pod-a", "pod-b"]), self.row(["pod-c"])])
        cdea = advice_decision(question, checks, 3, "cdea")
        direct = advice_decision(question, checks, 3, "direct_fill")
        self.assertIn("pod-c", cdea["selected"])
        self.assertIn("pod-a", direct["selected"])
        self.assertEqual(cdea["nominal_calls_to_branch"], 1)
        self.assertEqual(direct["nominal_calls_to_branch"], 2)
        self.assertEqual(refs, [1])
        self.assertEqual(cdea["verified_slots"], [])

    def test_duplicate_and_shared_goals(self):
        question, checks, _ = self.choices([self.row(["pod-a", "pod-b"]),
                                            self.row(["pod-a", "pod-b"]),
                                            self.row(["pod-a"])])
        decision = advice_decision(question, checks, 3)
        self.assertEqual(len(checks), 2)
        self.assertEqual(len(decision["branches"]), 2)
        self.assertIn("pod-a", decision["selected"])

    def test_only_bad_anchor_blocks_entire_joint_batch(self):
        self.assertIsNone(self.choices([self.row(["pod-a", self.offer("pod-b", 99)])]))
        self.assertEqual(len(self.choices([self.row(["pod-a", "pod-b"])], 1)[1]), 2)

    def test_advisor_specific_batch_retains_both_read_obligations(self):
        primary = self.offer("pod-a")
        second = self.offer("pod-b")
        row = self.candidate, {"next_checks": [primary],
                               "advisor_read_batch": [primary, second]}
        question, checks, _ = self.choices([row], 2)
        decision = advice_decision(question, checks, 2)
        self.assertEqual(len(checks), 2)
        self.assertEqual(len(decision["branches"]), 1)
        self.assertEqual(decision["nominal_calls_to_branch"], 2)
        self.assertEqual(decision["verified_slots"], [])
        self.assertEqual(self.choices([row], 1), self.choices([row], 3))

    def test_feasible_local_link_test_precedes_shorter_discovery(self):
        joint = self.row(["pod-b", "pod-c"])
        joint[1]["read_goal_kind"] = "local_link_test"
        rows = [self.row(["pod-a"]), joint]
        question, checks, _ = self.choices(rows, 3)
        cdea = advice_decision(question, checks, 3, "cdea")
        direct = advice_decision(question, checks, 3, "direct_fill")
        self.assertIn("pod-b", cdea["selected"])
        self.assertIn("pod-a", direct["selected"])
        priority = cdea["local_link_test_priority"]
        self.assertTrue(priority["priority_changed_selection"])
        self.assertIn("pod-a", priority["readiness_selection"])
        self.assertEqual(priority["nominal_costs"][cdea["selected"]], 2)
        self.assertEqual(cdea["verified_slots"], [])
        self.assertEqual(cdea["pool"], direct["pool"])
        question, checks, _ = self.choices(rows, 1)
        self.assertEqual(advice_decision(question, checks, 1), cdea)

    def test_filtered_joint_link_test_does_not_override_feasible_discovery(self):
        joint = self.row(["pod-b", "pod-c"])
        joint[1]["read_goal_kind"] = "local_link_test"
        question, checks, _ = self.choices([self.row(["pod-a"]), joint], 3)
        checks = [c for c in checks if "pod-c" not in c.signature]
        decision = advice_decision(question, checks, 3)
        self.assertIn("pod-a", decision["selected"])
        self.assertEqual(decision["verified_slots"], [])

    def test_removed_member_is_not_a_verified_read(self):
        question, checks, _ = self.choices([self.row(["pod-a", "pod-b"])])
        decision = advice_decision(question, checks[:1], 3)
        self.assertIsNone(decision["selected"])
        self.assertEqual(decision["verified_slots"], [])

    def test_discovery_and_typed_batches_share_admitted_pool_without_shortcuts(self):
        planned = self.choices([self.row(["pod-a", "pod-b"])])
        checks = [Check("pod", "DescribeResource", {"resource_type": "pod", "name": n, "namespace": "demo"})
                  for n in ("pod-a", "pod-c", "unobserved")]
        question, merged, refs = merge_discovery(planned, ("discovery", checks, [1]), self.ledger, self.registry)
        self.assertEqual(len(merged), 3)
        existing = next(c for c in merged if "pod-a" in c.signature)
        self.assertEqual(len(existing.read_groups), 1)
        self.assertEqual(len(existing.read_groups[0][1]), 2)
        discovery = next(c for c in merged if "pod-c" in c.signature)
        self.assertEqual(discovery.role, "inventory_discovery")
        self.assertEqual(discovery.evidence_refs, (1,))
        self.assertEqual(refs, [1])
        cdea = advice_decision(question, merged, 3)
        self.assertIn("pod-c", cdea["selected"])
        self.assertEqual(cdea["verified_slots"], [])

    def test_context_is_explicit_and_reset(self):
        state = State({"namespace": "demo"}, [self.step])
        self.assertIsNone(current_choices(state, self.registry, 3))
        with validator_advice(object(), {}):
            with patch("asrs_snapshot.evaluate_snapshot_candidates", return_value=[self.row(["pod-a"])]):
                advisor = CDEAAdvisor(SimpleNamespace(build=lambda _: "base"),
                                      self.registry, SimpleNamespace(remaining=3))
                question, checks, refs = advisor.choices(state)
                self.assertIn("observation-bound", question)
                self.assertEqual(refs, [1])
                self.assertEqual(checks[0].evidence_refs, (1,))
        self.assertIsNone(current_choices(state, self.registry, 3))


    def test_declared_tests_reach_real_advisor_selection(self):
        joint=self.row(["pod-b","pod-c"])
        joint[1]["next_check_obligations"]=["M","L"]
        question,checks,_=self.choices([self.row(["pod-a"]),joint])
        result=advice_decision(question,checks,3)
        self.assertIn("pod-b",result["selected"])
        self.assertTrue(result["quality_priority"]["changed_selection"])
        self.assertEqual(result["quality_priority"]["selected_score"],[0,2,1,0])
        self.assertEqual(result["verified_slots"],[])


    def test_observed_competition_prioritized_without_invented_lead(self):
        from asrs_decision import Candidate, Finding
        p=Finding(frozenset({1}))
        u=Finding()
        lead=Candidate("lead@app/demo","snapshot",p,p,p,u)
        rival=Candidate("rival@app/demo","snapshot",p,p,u,u)
        scope=["effect","demo","app/demo"]
        detail={"competition_scope_key":scope,"next_checks":[self.offer("pod-c")],
                "next_check_obligations":["L"]}
        ordinary=self.row(["pod-a","pod-b"])
        ordinary[1].update(next_check_obligations=["M","L"],read_goal_kind="local_link_test")
        rows=[(lead,{"competition_scope_key":scope}),(rival,detail),ordinary]
        question,checks,_=self.choices(rows)
        plan=advice_decision(question,checks,3)
        self.assertIn("pod-c",plan["selected"])
        self.assertEqual(plan["joint_priority"]["selected_score"][0],1)
        self.assertEqual(plan["verified_slots"],[])
        for different in (["different"],None):
            detail["competition_scope_key"]=different
            question,checks,_=self.choices(rows)
            plan=advice_decision(question,checks,3)
            self.assertNotIn("joint_priority",plan)
            self.assertIn("pod-a",plan["selected"])


    def test_refuted_exclusion_does_not_discard_bound_material_rival(self):
        from asrs_decision import Candidate, Finding
        p,u,n=Finding(frozenset({1})),Finding(),Finding(negative=frozenset({1}))
        scope=["effect","demo","app/demo"]
        lead=Candidate("lead@app/demo","snapshot",p,p,p,n)
        rival=Candidate("rival@app/demo","snapshot",p,p,u,n)
        detail={"competition_scope_key":scope,"next_checks":[self.offer("pod-c")],
                "next_check_obligations":["L"]}
        question,checks,_=self.choices([(lead,{"competition_scope_key":scope}),(rival,detail)])
        plan=advice_decision(question,checks,3)
        self.assertEqual(plan["joint_priority"]["selected_score"][0],1)
        self.assertEqual(plan["verified_slots"],[])
        self.assertIsNone(self.choices([(rival,detail)]))
        detail["competition_scope_key"]=["different"]
        self.assertIsNone(self.choices([(lead,{"competition_scope_key":scope}),(rival,detail)]))
        detail["competition_scope_key"]=scope
        from dataclasses import replace
        self.assertIsNone(self.choices([(lead,{"competition_scope_key":scope}),
                                       (replace(rival,mechanism=n),detail)]))

    def test_identity_discovery_reused_with_original_admission_guard(self):
        row=self.candidate,{"graded_binding_next_checks":[self.offer("pod-a")],
                            "graded_binding_obligations":["B"]}
        question,checks,_=self.choices([row])
        plan=advice_decision(question,checks,3)
        self.assertIn("pod-a",plan["selected"])
        self.assertEqual(plan["quality_priority"]["selected_score"],[0,1,1,1])
        self.assertNotIn("joint_priority",plan)
        self.assertEqual(plan["verified_slots"],[])
        for offer in (self.offer("unobserved"),self.offer("pod-a",99)):
            row[1]["graded_binding_next_checks"]=[offer]
            self.assertIsNone(self.choices([row]))


    def test_certificate_batch_is_not_a_local_condition_or_implicit_pair(self):
        from asrs_decision import Candidate, Finding
        p=Finding(frozenset({1}))
        lead=Candidate("lead@app/demo","snapshot",p,p,p,Finding())
        info={"competition_scope_key":["effect","demo"],
              "graded_creation_certificate_next_checks":[self.offer("pod-a"),self.offer("pod-b")],
              "graded_creation_minimum_reads":3}
        self.assertEqual(self.choices([(lead,info)],0),self.choices([(lead,info)],3))
        question,checks,_=self.choices([(lead,info)],3)
        plan=advice_decision(question,checks,3)
        self.assertEqual(plan["nominal_calls_to_branch"],2)
        self.assertEqual(plan["quality_priority"]["selected_score"],[1,0,1,0])
        self.assertNotIn("joint_priority",plan)
        self.assertEqual(plan["verified_slots"],[])
        info["graded_creation_certificate_next_checks"][1]=self.offer("pod-b",99)
        self.assertIsNone(self.choices([(lead,info)],3))



    def alternative_row(self, paths):
        from asrs_decision import Candidate, Finding
        u = Finding()
        candidate = Candidate("cause@app/demo", "snapshot", u, u, u, u)
        return candidate, {"advisor_read_alternatives": paths,
                           "next_check_obligations": ["M", "L"],
                           "read_goal_kind": "local_link_test"}

    def test_equivalent_joint_paths_are_not_flattened_or_double_counted(self):
        row = self.alternative_row([[self.offer("pod-a"), self.offer("pod-b")],
                                    [self.offer("pod-a"), self.offer("pod-c")]])
        question, checks, _ = self.choices([row])
        result = advice_decision(question, checks, 3)
        self.assertEqual(len(result["branches"]), 2)
        self.assertEqual(len({b["direction"] for b in result["branches"]}), 1)
        self.assertEqual(result["nominal_calls_to_branch"], 2)
        self.assertEqual(result["quality_priority"]["selected_score"], [1, 2, 1, 0])
        self.assertEqual(result["verified_slots"], [])
        self.assertEqual(self.choices([row], 1), self.choices([row], 3))
        partial = [c for c in checks if "pod-a" not in c.signature]
        self.assertIsNone(advice_decision(question, partial, 3)["selected"])

    def test_invalid_alternative_does_not_poison_or_shorten_valid_path(self):
        row = self.alternative_row([[self.offer("pod-a"), self.offer("pod-b", 99)],
                                    [self.offer("pod-b"), self.offer("pod-c")]])
        question, checks, refs = self.choices([row])
        self.assertEqual(len(checks), 2)
        self.assertEqual(refs, [1])
        result = advice_decision(question, checks, 3)
        self.assertEqual(len(result["branches"]), 1)
        self.assertEqual(result["nominal_calls_to_branch"], 2)
        self.assertTrue(all("pod-a" not in c.signature for c in checks))
        self.assertEqual(self.choices([row], 1), self.choices([row], 3))

    def test_alternative_contract_rejects_empty_untyped_and_refuted(self):
        from dataclasses import replace
        from asrs_decision import Finding
        row = self.alternative_row([[], [self.offer("pod-a", 99)], "invalid"])
        row[1]["next_checks"] = [self.offer("pod-c")]
        self.assertIsNone(self.choices([row]))
        row = self.alternative_row([[self.offer("pod-a")]])
        row[1]["next_check_obligations"] = []
        self.assertIsNone(self.choices([row]))
        row = self.alternative_row([[self.offer("pod-a")]])
        for finding in (Finding(negative=frozenset({1})),
                        Finding(source_conflicts=frozenset({1}))):
            self.assertIsNone(self.choices([(replace(row[0], mechanism=finding), row[1])]))

    def test_alternative_budget_and_removed_member_do_not_create_evidence(self):
        row = self.alternative_row([[self.offer("pod-a"), self.offer("pod-b")],
                                    [self.offer("pod-c")]])
        question, checks, _ = self.choices([row], 1)
        self.assertEqual(len(checks), 3)
        self.assertEqual(self.choices([row], 1), self.choices([row], 3))
        result = advice_decision(question, checks, 1)
        self.assertEqual(result["verified_slots"], [])
        self.assertEqual(result["nominal_calls_to_branch"], 1)
        self.assertEqual(row[0].conditions["M"], "unknown")
        self.assertEqual(row[0].conditions["L"], "unknown")


    def test_performance_identity_paths_are_or_not_joint_or_causal(self):
        import json
        from test_asrs_performance import PerformanceTest
        class YAMLArgs(BaseModel):
            app_name: str
        registry={"GetAppYAML":SimpleNamespace(args_schema=YAMLArgs),
                  "DescribeResource":SimpleNamespace(args_schema=Describe)}
        state=State({"namespace":"demo"},[
            SimpleNamespace(step_id=1,action_type="tool",action_name="GetAlerts",
                action_input={},observation=json.dumps(PerformanceTest().numeric_sample()),error=None)])
        with validator_advice(None,{},observable=True):
            question,checks,refs=current_choices(state,registry,1)
            self.assertEqual({c.tool for c in checks},{"GetAppYAML","DescribeResource"})
            self.assertEqual({g[2] for c in checks for g in c.condition_groups},{"B"})
            self.assertTrue(all(not c.decision_groups for c in checks))
            self.assertEqual(len({g[0] for c in checks for g in c.read_groups}),1)
            self.assertTrue(all(len(g[1])==1 for c in checks for g in c.read_groups))
            decision=advice_decision(question,checks,1)
            self.assertIsNotNone(decision["selected"])
            self.assertEqual(decision["verified_slots"],[])
            state.history.append(SimpleNamespace(step_id=2,action_type="tool",action_name="DescribeResource",
                action_input={"resource_type":"deployments","name":"app","namespace":"demo"},
                observation=("Name: app\nNamespace: demo\nSelector: app=app\n"
                             "Replicas: 1 desired | 1 updated | 1 total | 1 available | 0 unavailable\n"),error=None))
            self.assertIsNone(current_choices(state,registry,1))

    def test_proactive_performance_identity_requires_a_current_mechanism_path(self):
        import json
        from test_asrs_performance import PerformanceTest
        from asrs_performance import performance_proposals,performance_conditions
        from cdea_workload_discovery import aggregate_only_discovery_targets
        class YAMLArgs(BaseModel):
            app_name: str
        registry={"GetAppYAML":SimpleNamespace(args_schema=YAMLArgs),
                  "DescribeResource":SimpleNamespace(args_schema=Describe)}
        for informative in (False,True):
            ledger=EvidenceLedger("demo")
            data=PerformanceTest().numeric_sample()
            if not informative:
                data["alerts"][0]["evidence"]=["THROUGHPUT_DROP [RPS] | observed",
                    "LATENCY_DEGRADATION [Slow Response] | observed"]
            ledger.append(SimpleNamespace(step_id=1,action_name="GetAlerts",action_input={},
                observation=json.dumps(data),error=None))
            candidates=performance_proposals(ledger,observable=True)
            rows=[performance_conditions(ledger,p,observable=True) for p in candidates]
            self.assertTrue(rows)
            before=[dict(c.conditions) for c,_ in rows]
            legacy=candidate_choices(rows,ledger,registry,3)
            self.assertIsNotNone(legacy)
            new=candidate_choices(rows,ledger,registry,3,defer_aggregate_only_discovery=True)
            if informative:
                self.assertEqual({c.tool for c in new[1]},{"GetAppYAML","DescribeResource"})
                self.assertNotIn("app",aggregate_only_discovery_targets(rows))
            else:
                self.assertIsNone(new)
                self.assertIn("app",aggregate_only_discovery_targets(rows))
            self.assertEqual(before,[dict(c.conditions) for c,_ in rows])
            self.assertTrue(all(v=="unknown" for c,_ in rows for v in c.conditions.values()))

    def test_observable_advisor_uses_native_alert_without_promoting_evidence(self):
        import json
        from test_asrs_performance import PerformanceTest
        class YAMLArgs(BaseModel):
            app_name: str
        registry = {"GetAppYAML": SimpleNamespace(args_schema=YAMLArgs)}
        state = State({"namespace":"demo"}, [
            SimpleNamespace(step_id=1, action_type="tool", action_name="GetAlerts",
                action_input={}, observation=json.dumps(PerformanceTest().numeric_sample()), error=None)])
        with validator_advice(None, {}):
            self.assertIsNone(current_choices(state, registry, 3))
        with validator_advice(None, {}, observable=True):
            question, checks, refs = current_choices(state, registry, 3)
            self.assertEqual(refs,[1])
            self.assertEqual(len(checks),1)
            self.assertEqual(checks[0].tool,"GetAppYAML")
            self.assertEqual(checks[0].arguments,{"app_name":"app"})
            result=advice_decision(question,checks,3)
            self.assertIn("GetAppYAML",result["selected"])
            self.assertEqual(result["verified_slots"],[])
        self.assertIsNone(current_choices(state, registry, 3))


if __name__ == "__main__":
    unittest.main()
