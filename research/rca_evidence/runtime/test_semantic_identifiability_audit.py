import copy
import unittest
from semantic_identifiability_audit import collision_summary, representations
import test_performance_semantic_review


class IdentifiabilityAuditTest(unittest.TestCase):
    def test_provenance_not_mechanism_and_exact_source_distinction(self):
        packet=test_performance_semantic_review.SemanticReviewTest().packet()
        modified=copy.deepcopy(packet)
        modified["signal"]["window"]="different window"
        modified["signal"]["ref"]=999
        modified["sources"][0]["ref"]=999
        modified["sources"].reverse()
        self.assertEqual(representations(packet),representations(modified))
        modified["sources"][0]["text"]+="\n// different captured text"
        a,b=representations(packet),representations(modified)
        self.assertEqual(a["aggregate_signal"],b["aggregate_signal"])
        self.assertNotEqual(a["displayed_source"],b["displayed_source"])
        self.assertNotEqual(a["combined"],b["combined"])

    def test_mixed_labels_bound_only_projected_forced_classification(self):
        report=collision_summary({"one":["cpu_correct","cpu_correct","cpu_incorrect"],
                                  "two":["cpu_incorrect"],"three":["cpu_correct"]})
        self.assertEqual(report["scored_items"],5)
        self.assertEqual(report["mixed_label_groups"],1)
        self.assertEqual(report["items_in_mixed_groups"],3)
        self.assertEqual(report["minimum_errors_if_forced_binary_on_this_projection"],1)
        self.assertEqual(report["empirical_oracle_upper_bound"],0.8)
        self.assertIsNone(collision_summary({})["empirical_oracle_upper_bound"])


if __name__=="__main__":
    unittest.main()
