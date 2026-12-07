"""Contracts for expanded development probe sampling and ASRS diagnostics."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from benchmark_advisor_probe import exposed_cases, final_condition_summary, inventory_wires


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
