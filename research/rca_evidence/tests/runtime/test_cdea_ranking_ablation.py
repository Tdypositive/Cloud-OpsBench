import unittest
from copy import deepcopy
from cdea_ranking_ablation import compare_plans


class RankingAblationTest(unittest.TestCase):
    def plans(self):
        full={"pool":[{"signature":"a"},{"signature":"b"}],"branches":[{"direction":"b"}],
              "verified_slots":[],"remaining_calls":50,"selected":"b",
              "policy_comparison":{"direct_fill":"a","feasible_actions":2},
              "quality_priority":{"status":"evaluated"}}
        legacy=deepcopy(full);legacy["selected"]="a"
        direct=deepcopy(legacy)
        return {"quality_cdea":full,"legacy_cdea":legacy,"direct_fill":direct}

    def test_rank_difference_with_equal_pool(self):
        result=compare_plans(self.plans())
        self.assertTrue(result["legacy_vs_quality_different"])
        self.assertTrue(result["direct_vs_quality_different"])
        self.assertFalse(result["direct_vs_legacy_different"])
        self.assertNotIn("selected",result)

    def test_changed_pool_goals_or_ceiling_rejected(self):
        for key,value in (("pool",[]),("branches",[]),("verified_slots",["a"]),("remaining_calls",49)):
            plans=self.plans()
            plans["legacy_cdea"][key]=value
            with self.assertRaises(ValueError):
                compare_plans(plans)

    def test_wrong_direct_control_rejected(self):
        plans=self.plans()
        plans["direct_fill"]["selected"]="b"
        with self.assertRaises(ValueError):
            compare_plans(plans)


if __name__=="__main__":
    unittest.main()
