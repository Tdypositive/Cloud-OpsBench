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

    def test_preserve_stronger_nominal_rank_and_cost(self):
        self.decision["quality_priority"]["scores"][self.b.signature]=[0,1]
        self.assertIsNone(choose(self.pool,self.decision,2,self.values))
        self.decision["quality_priority"]["scores"][self.b.signature]=[1,1]
        self.decision["nominal_plans"][1]["calls"]=2
        self.assertIsNone(choose(self.pool,self.decision,2,self.values))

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
