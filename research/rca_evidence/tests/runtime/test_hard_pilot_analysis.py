import unittest
from hard_pilot_analysis import paired_interval


class HardAnalysisTest(unittest.TestCase):
    def test_paired_signs_and_deterministic_interval(self):
        d=[1,0,-1,1]
        r=paired_interval(d)
        self.assertEqual(r,paired_interval(d))
        self.assertEqual((r["improved"],r["unchanged"],r["worsened"]),(2,1,1))
        self.assertEqual(r["mean"],.25)
        self.assertLessEqual(r["descriptive_percentile_interval"][0],.25)
        self.assertGreaterEqual(r["descriptive_percentile_interval"][1],.25)
    def test_targeted_subset_exact_and_fails_if_parent_missing_case(self):
        from expanded_native_cohort import targeted_subset,TARGETED_THREE
        parent=list(TARGETED_THREE)+["boutique/codedefect/"+str(i) for i in range(1,10)]
        self.assertEqual(targeted_subset(parent),list(TARGETED_THREE))
        with self.assertRaises(ValueError):
            targeted_subset(parent[1:]+["boutique/codedefect/100"])
        with self.assertRaises(ValueError):
            targeted_subset(parent[:-1]+[parent[0]])
    def test_missing_not_imputed_and_constant_difference(self):
        self.assertIsNone(paired_interval([]))
        self.assertEqual(paired_interval([1,1])["descriptive_percentile_interval"],[1,1])


if __name__=="__main__":
    unittest.main()
