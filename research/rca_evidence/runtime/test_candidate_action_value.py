import unittest
from cdea_actions import Check
from candidate_action_value import obligations,profile,choose,apply
from diagnostic_effect import attach_action_feedback
from types import SimpleNamespace


def action(name,h,k,group=None):
    sig=Check("validator_read",name,{}).signature
    goal=frozenset(group or [sig])
    label=frozenset({"test:"+h+k})
    return Check("validator_read",name,{},read_groups=((label,goal),),
        condition_groups=((label,goal,k),),candidate_groups=((label,goal,h,k),))


class CandidateValueTests(unittest.TestCase):
    def setUp(self):
        self.a=action("A","a","M")
        self.b=action("B","b","M")
        self.pool=[self.a,self.b]
        self.values={"a":dict(B="supported",M="unknown",L="unknown"),
                     "b":dict(B="supported",M="unknown",L="supported")}
        self.decision=dict(selected=self.a.signature,
            quality_priority=dict(status="evaluated",scores={x.signature:[1,1] for x in self.pool}),
            nominal_plans=[dict(signature=x.signature,calls=1,search_limited=False) for x in self.pool],
            policy_comparison=dict(cdea=self.a.signature,direct_fill=self.a.signature,search_limited=False))

    def test_equal_rank_prefers_last_local_gap(self):
        d=apply(self.pool,self.decision,2,self.values)
        self.assertEqual(d["selected"],self.b.signature)
        self.assertEqual(d["policy_comparison"]["cdea"],self.b.signature)
        self.assertEqual(d["novel_nominal_slots"],[self.b.signature])

    def test_feedback_changes_priority_without_tool_penalty(self):
        self.values["b"]["M"]="supported"
        self.assertIsNone(choose(self.pool,self.decision,2,self.values))
        self.values["b"]["M"]="unknown"
        self.values["b"]["L"]="conflict"
        self.assertIsNone(choose(self.pool,self.decision,2,self.values))

    def test_preserve_stronger_evidence_rank_not_nominal_cost(self):
        self.decision["quality_priority"]["scores"][self.b.signature]=[0,1]
        self.assertIsNone(choose(self.pool,self.decision,2,self.values))
        self.decision["quality_priority"]["scores"][self.b.signature]=[1,1]
        self.decision["nominal_plans"][1]["calls"]=2
        self.assertEqual(choose(self.pool,self.decision,0,self.values)["selected"],self.b.signature)

    def test_preserve_joint_and_contrast_priority(self):
        self.decision["joint_priority"]=dict(status="evaluated",scores={self.a.signature:[2],self.b.signature:[1]})
        self.assertIsNone(choose(self.pool,self.decision,2,self.values))
        del self.decision["joint_priority"]
        self.decision["contrast_priority"]={"changed":True}
        self.assertIsNone(choose(self.pool,self.decision,2,self.values))

    def test_incomplete_group_has_no_candidate_value(self):
        b=action("B","b","M",[self.a.signature,self.b.signature])
        self.assertEqual(obligations(b,[self.a,b],2),[])
        self.assertEqual(profile(b,[self.a,b],2,self.values),0)

    def test_exact_candidate_effect_match(self):
        effect=dict(attributed=[dict(candidate="a",condition="M"),dict(candidate="b",condition="L")])
        ledger=SimpleNamespace(actions=[dict(ref=-1,effect=effect)])
        record=dict(read=dict(receipt=dict(step=-1)),selected_basis=dict(declared_tests=["M","L"],
            candidate_obligations=[dict(candidate="b",condition="M"),dict(candidate="b",condition="L")]))
        attach_action_feedback(record,ledger)
        self.assertEqual(record["actual_diagnostic_effect"]["declared_candidate_matches"],
                         [dict(candidate="b",condition="L")])


class PlannerCandidateIntegrationTests(unittest.TestCase):
    def setUp(self):
        from cdea import advice_decision
        self.plan=advice_decision
        # Two generic obligations make the legacy quality rank of A higher
        # than B, even though B addresses a currently bound comparison.
        from dataclasses import replace
        self.a=action("A","unrelated","M")
        g=frozenset({self.a.signature})
        label=frozenset({"other-test"})
        self.a=replace(self.a,read_groups=self.a.read_groups+((label,g),),
            condition_groups=self.a.condition_groups+((label,g,"L"),),
            candidate_groups=self.a.candidate_groups+((label,g,"unrelated","L"),))
        self.b=action("B","h1","M")
        self.state={"V":{h:dict(B="supported",M="unknown",L="unknown",X="unknown")
                         for h in ("h1","h2","unrelated")},
            "semantic":{"claim_comparisons":[{"candidates":["h1","h2"],"axis":"mechanism"}]}}
        self.pool=[self.a,self.b]

    def test_real_planner_prefers_pair_test_over_ordinary_coverage(self):
        old=self.plan("question",self.pool,2)
        new=self.plan("question",self.pool,2,candidate_state=self.state)
        self.assertEqual(old["selected"],self.a.signature)
        self.assertEqual(new["selected"],self.b.signature)
        self.assertEqual(new["nominal_completion"],[repr(sorted(self.b.read_groups[0][0]))])
        self.assertEqual(new["novel_nominal_slots"],[self.b.signature])
        self.assertEqual(new["nominal_calls_to_branch"],1)
        self.assertEqual(new["policy_comparison"]["cdea"],self.b.signature)
        self.assertEqual(new["quality_priority"]["selected_score"],new["quality_priority"]["scores"][self.b.signature])
        self.assertTrue(new["candidate_value_priority"]["changed"])
        self.assertEqual(new["candidate_value_priority"]["selected_pair_tests"][0]["obligations"],
                         [{"candidate":"h1","condition":"M"}])

    def test_no_pair_or_unbound_pair_cannot_override(self):
        self.state["V"]["h2"]["B"]="unknown"
        new=self.plan("question",self.pool,2,candidate_state=self.state)
        self.assertEqual(new["selected"],self.a.signature)
        self.assertEqual(new["candidate_value_priority"]["status"],"no_bound_shared_source_pair")
        self.state["V"]["h2"]["B"]="supported"
        self.state["V"]["h1"]["M"]="refuted"
        self.assertEqual(self.plan("question",self.pool,2,candidate_state=self.state)["selected"],self.a.signature)

    def test_explicit_link_test_preserved(self):
        from dataclasses import replace
        a=replace(self.a,decision_groups=self.a.read_groups)
        new=self.plan("question",[a,self.b],2,candidate_state=self.state)
        self.assertEqual(new["selected"],a.signature)
        self.assertEqual(new["candidate_value_priority"]["status"],"no_admitted_pair_test")

    def test_complete_batch_not_assumed_reachable(self):
        from candidate_action_value import pair_targets
        b=action("B","h1","M",[self.b.signature,"missing"])
        self.assertEqual(pair_targets(b,[self.a,b],2,self.state),[])
        self.assertEqual(pair_targets(self.b,self.pool,0,self.state),pair_targets(self.b,self.pool,3,self.state))

    def test_direct_fill_remains_unchanged(self):
        before=self.plan("question",self.pool,2,"direct_fill")
        after=self.plan("question",self.pool,2,"direct_fill",candidate_state=self.state)
        self.assertEqual(before,after)
