"""Contracts for expanded development probe sampling and ASRS diagnostics."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from benchmark_advisor_probe import (exposed_cases, final_condition_summary, inventory_wires,
                                     competition_summary, paired_bml_transitions, first_bml_cost, paired_first_bml)


class ExpandedAdvisorProbeTest(unittest.TestCase):
    def test_fixed_inventory_has_no_case_specific_identities(self):
        self.assertEqual(inventory_wires("demo"), [
            {"tool": "GetResources", "arguments": {"namespace": "demo", "resource_type": "pods"}},
            {"tool": "GetResources", "arguments": {"namespace": "demo", "resource_type": "deployments"}},
        ])

    def test_only_explicit_exposed_case_union(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cohort.json"
            path.write_text(json.dumps({"schema": 1, "purpose": "development_only_not_confirmatory_test",
                "cases": ["boutique/admission/4"], "provenance": {
                    "detailed_reads_this_development_sequence": ["boutique/startup/1", "boutique/admission/4"]}}))
            cases, digest = exposed_cases(path)
        self.assertEqual(cases, ["boutique/admission/4", "boutique/startup/1"])
        self.assertEqual(len(digest), 64)

    def test_first_bml_cost_separates_initial_support_and_unreached(self):
        def row(strategy, hits):
            return {"case": "boutique/scheduling/1", "candidate": "advisor", "budget": 2,
                    "strategy": strategy, "executed": [{}, {}],
                    "condition_checkpoints": [{"calls": i, "local_bml": ["h"] if hit else []}
                                              for i, hit in enumerate(hits)]}
        a, b = row("cdea", [False, True, False]), row("direct_fill", [False, False, True])
        self.assertEqual(first_bml_cost(a), 1)
        self.assertEqual(first_bml_cost(row("cdea", [True, False, False])), 0)
        self.assertIsNone(first_bml_cost(row("cdea", [False, False, False])))
        report = paired_first_bml([a, b])
        self.assertEqual(report["counts"]["cdea_first_fewer_calls"], 1)
        self.assertEqual(report["ever_reached_by_followup_budget"]["2"]["cdea"], [0, 1, 1])
        self.assertEqual(report["ever_reached_by_followup_budget"]["2"]["direct_fill"], [0, 0, 1])

    def test_incomplete_checkpoint_sequence_is_rejected(self):
        with self.assertRaises(ValueError):
            first_bml_cost({"executed": [{}], "condition_checkpoints": [{"calls": 0, "local_bml": []}]})

    def test_pair_transition_distinguishes_support_from_any_state_change(self):
        supported = dict(B="supported", M="supported", L="supported", X="unknown")
        incomplete = supported | {"L": "unknown"}
        rows = [{"case": "boutique/scheduling/1", "candidate": "advisor", "budget": 4,
                 "strategy": strategy, "final_conditions": conditions}
                for strategy, conditions in (("cdea", {"a": supported, "b": incomplete}),
                                             ("direct_fill", {"a": incomplete, "b": supported}))]
        report = paired_bml_transitions(rows)
        self.assertEqual(report["counts"]["pairs"], 1)
        self.assertEqual(report["counts"]["cdea_only_local_bml"], 1)
        self.assertEqual(report["counts"]["direct_fill_only_local_bml"], 1)
        self.assertEqual(report["different_final_state_pairs"][0]["cdea_only_local_bml"], ["a"])

    def test_competitor_read_availability_not_coverage(self):
        gap = {"eligible_rivals": ["rival@app/app"], "coverage_read_available": False,
               "scope_key": ["test", "demo", "app/app"],
               "rivals": [{"state": "unknown_current_read_available"}],
               "coverage_limits": ["attempt_scope_unverified"]}
        report = competition_summary([{"competition_gaps": [gap]}])
        self.assertEqual(report["counts"]["leads_with_admitted_rival_batch"], 1)
        self.assertEqual(report["counts"]["leads_without_coverage_read"], 1)
        self.assertEqual(report["rival_states"]["unknown_current_read_available"], 1)

    def test_local_attribution_does_not_count_as_exclusion(self):
        def condition(x):
            return dict(B="supported", M="supported", L="supported", X=x)
        report = final_condition_summary([
            {"final_conditions": {"a": condition("unknown"), "b": condition("refuted")}},
            {"final_conditions": {"c": condition("supported")}},
            {"final_conditions": {}},
        ])
        self.assertEqual(report["runs"], 3)
        self.assertEqual(report["runs_with_local_bml"], 2)
        self.assertEqual(report["runs_with_multiple_local_bml"], 1)
        self.assertEqual(report["runs_with_fully_supported_candidate"], 1)
        self.assertEqual(report["local_bml_x_unknown"], 1)
        self.assertEqual(report["local_bml_x_refuted"], 1)


if __name__ == "__main__":
    unittest.main()
