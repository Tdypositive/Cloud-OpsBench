"""Semantic input acquisition is not causal proof or stop control."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from cdea_actions import Check
from native_semantic_acquisition import semantic_input_choices,prefer_semantic_inputs


def candidate(**conditions):
    return SimpleNamespace(scope="snapshot",conditions=dict(B="supported",M="unknown",L="unknown",X="unknown")|conditions)


class SemanticAcquisitionTest(unittest.TestCase):
    def setUp(self):
        self.offers=[{"tool":"GetSourceCode","arguments":{"app_name":"example","file_path":p},"basis":1}
                     for p in ("main.py","helper.py")]
        self.checks=[Check("validator_read",o["tool"],o["arguments"]) for o in self.offers]
        self.admitted={c.signature:(c,{1}) for c in self.checks}
        self.evaluated=[(candidate(),{"semantic_source_checks":self.offers})]

    def test_joint_batch_has_no_condition_or_decision_credit(self):
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,False)):
            plan=semantic_input_choices(self.evaluated,None,None,2)
        group=frozenset(self.admitted)
        self.assertEqual(len(plan[1]),2)
        for check in plan[1]:
            self.assertEqual(check.read_groups,((group,group),))
            self.assertEqual(check.evidence_refs,(1,))
            self.assertEqual(check.role,"semantic_comparison_input")
            self.assertFalse(check.condition_groups or check.decision_groups or check.competition_groups)

    def test_rejected_incomplete_or_unaffordable_batch_is_not_shortcut(self):
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,True)):
            self.assertIsNone(semantic_input_choices(self.evaluated,None,None,2))
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,False)):
            self.assertIsNone(semantic_input_choices(self.evaluated,None,None,1))

    def test_bound_consistent_candidate_required(self):
        for change in ({"B":"unknown"},{"M":"refuted"},{"L":"conflict"},{"X":"refuted"}):
            with patch("native_semantic_acquisition.admit_read_batch") as admission:
                self.assertIsNone(semantic_input_choices([(candidate(**change),{"semantic_source_checks":self.offers})],None,None,2))
                admission.assert_not_called()

    def test_preserve_declared_native_tests_and_prefer_semantic_to_speculation(self):
        g=frozenset({"test"})
        direct=Check("validator_read","DescribeResource",{},condition_groups=((g,g,"M"),))
        discovery=Check("performance_workload_discovery","DescribeResource",{})
        typed=("direct",[direct],[1])
        speculative=("discovery",[discovery],[1])
        with patch("native_semantic_acquisition.admit_read_batch",return_value=(self.admitted,False)):
            self.assertIs(prefer_semantic_inputs(typed,self.evaluated,None,None,2),typed)
            self.assertEqual(prefer_semantic_inputs(speculative,self.evaluated,None,None,2)[1][0].role,
                             "semantic_comparison_input")
            self.assertIs(prefer_semantic_inputs(speculative,[],None,None,2),speculative)


if __name__=="__main__":
    unittest.main()
