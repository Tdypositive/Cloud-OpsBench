"""Quality-first selection: nominal test opportunities, not verified facts."""
import unittest

from cdea import Action, Branch, Question, select
from unittest.mock import patch


def action(name, outputs, prerequisites=()):
    return Action(name, frozenset(outputs), frozenset(prerequisites))


def branch(name, slots, targets=(), decisive=False):
    return Branch(name, frozenset(slots), "conditional test", decisive, frozenset(targets))


class QualityFirstTest(unittest.TestCase):
    def run_pair(self, actions, branches, budget=6, attempted=()):
        q=Question("current admitted evidence obligations",tuple(branches))
        return [select(q,set(),actions,set(attempted),budget,policy,quality_first=quality)
                for quality,policy in ((False,"cdea"),(True,"cdea"),(True,"direct_fill"))]

    def test_longer_typed_path_can_precede_shorter_untyped_read(self):
        actions=[action("a-discover",["s"]),action("b-test",["a"]),action("c-finish",["b"],["a"])]
        branches=[branch("discovery",["s"]),branch("mechanism",["a","b"],["M","L"])]
        old,new,direct=self.run_pair(actions,branches)
        self.assertEqual(old["selected"],"a-discover")
        self.assertEqual(new["selected"],"b-test")
        self.assertEqual(new["nominal_calls_to_branch"],2)
        self.assertEqual(new["quality_priority"]["selected_score"],[0,2,1,0])
        self.assertEqual(new["quality_priority"]["legacy_score"],[0,0,0,0])
        self.assertTrue(new["quality_priority"]["changed_selection"])
        self.assertEqual(new["pool"],direct["pool"])
        self.assertEqual(new["policy_comparison"],direct["policy_comparison"])
        self.assertEqual(new["verified_slots"],[])

    def test_decision_goal_credit_requires_relevance_and_reachability(self):
        actions=[action("a-unrelated",["u"]),action("b-first",["p"]),
                 action("c-test",["t"],["p"])]
        branches=[branch("ordinary",["u"],["B"]),branch("rival",["t"],["M"],True)]
        old,new,_=self.run_pair(actions,branches,3)
        self.assertEqual(new["selected"],"b-first")
        self.assertEqual(new["quality_priority"]["scores"]["a-unrelated"],[0,1,1,1])
        self.assertEqual(new["quality_priority"]["scores"]["b-first"],[1,1,1,0])
        _,limited,_=self.run_pair(actions,branches,1)
        self.assertEqual(limited["selected"],"a-unrelated")
        self.assertNotIn("b-first",limited["quality_priority"]["scores"])

    def test_duplicate_and_alternative_goals_do_not_multiply_batch_credit(self):
        actions=[action("a",["a","b"]),action("b",["c"])]
        branches=[branch("same",["a"],["B"]),branch("same",["b"],["B"]),
                  branch("same",["a"],["B"]),branch("other",["c"],["M","L"])]
        _,new,_=self.run_pair(actions,branches)
        self.assertEqual(new["quality_priority"]["scores"]["a"],[0,1,1,1])
        self.assertEqual(new["selected"],"b")
        self.assertEqual(new["quality_priority"]["scores"]["b"],[0,2,1,1])

    def test_incomplete_search_preserves_legacy_selection(self):
        actions=[action("a",["a"]),action("b",["b"])]
        branches=[branch("one",["a"],["B"]),branch("two",["b"],["M","L"])]
        with patch("cdea_quality.MAX_TARGET_SEARCHES",0):
            old,new,_=self.run_pair(actions,branches)
        self.assertEqual(old["selected"],new["selected"])
        self.assertEqual(new["quality_priority"]["status"],"search_limited")
        self.assertTrue(new["policy_comparison"]["search_limited"])
        self.assertNotIn("scores",new["quality_priority"])


    def test_joint_plan_does_not_sum_incompatible_future_tests(self):
        # a enables two rivals but only one can complete with two calls.
        # b completes both directly. Independent reachability alone ties them.
        from dataclasses import replace
        actions=[action("a",["p"]),action("b",["x","y"]),action("x",["x"],["p"]),action("y",["y"],["p"])]
        branches=[replace(branch("r1",["x"],["M"]),competition_targets=frozenset({("lead","r1")})),
                  replace(branch("r2",["y"],["M"]),competition_targets=frozenset({("lead","r2")}))]
        _,new,direct=self.run_pair(actions,branches,2)
        self.assertEqual(new["joint_priority"]["scores"]["a"][0],1)
        self.assertEqual(new["joint_priority"]["scores"]["b"][0],2)
        self.assertEqual(new["selected"],"b")
        self.assertEqual(new["pool"],direct["pool"])
        self.assertEqual(new["verified_slots"],[])

    def test_alternative_goal_credit_is_not_duplicated(self):
        from dataclasses import replace
        pair=frozenset({("lead","rival")})
        actions=[action("a",["p"]),action("b",["x"]),action("c",["y"],["p"])]
        branches=[replace(branch("same",["x"],["M"]),competition_targets=pair),
                  replace(branch("same",["y"],["M"]),competition_targets=pair)]
        _,new,_=self.run_pair(actions,branches,3)
        self.assertEqual(new["joint_priority"]["scores"]["a"][0],1)
        self.assertEqual(new["joint_priority"]["scores"]["b"][0],1)

    def test_blocking_pair_beats_many_ordinary_goals_and_search_limit_falls_back(self):
        from dataclasses import replace
        actions=[action("a",["x","y","z"]),action("b",["r"])]
        branches=[branch(k,[k],["M","L"],True) for k in "xyz"]
        branches.append(replace(branch("r",["r"],["M"]),competition_targets=frozenset({("lead","rival")})))
        _,new,direct=self.run_pair(actions,branches)
        self.assertEqual(new["selected"],"b")
        self.assertEqual(direct["selected"],"a")
        self.assertEqual(new["joint_priority"]["selected_score"][0],1)
        with patch("cdea_quality.MAX_JOINT_STATES",0):
            _,fallback,_=self.run_pair(actions,branches)
            self.assertEqual(fallback["selected"],"a")
            self.assertEqual(fallback["joint_priority"]["status"],"search_limited")
            self.assertTrue(fallback["policy_comparison"]["search_limited"])


if __name__=="__main__":
    unittest.main()
