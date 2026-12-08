"""No-network experiment preflight and resumability regression tests."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from adapters import model_configuration
from experiment_execution import (append_event, model_accounting, resume_boundary,
                                  session_error_path)
from experiment_preflight import budget_envelope, connection_status
from native_reference import iteration_cap, native_case_config, reference_plan
from run_development import (FACTORIAL_ARMS, ACQUISITION_ARMS, acquisition, acceptance, load_expanded_cohort,
                             make_plan, native_source_fingerprint, verify_plan, summarize_records)


class ExperimentPreflightTest(unittest.TestCase):
    def options(self):
        return dict(model="test-model", temperature=0.6, qwen=False,
                    tools=20, models=30, diagnostic_tokens=550, review_tokens=550,
                    seed=7, code_revision="fixture")

    def fixture(self, directory):
        root = Path(directory)
        case = "boutique/admission/41"
        folder = root / "benchmark" / case
        folder.mkdir(parents=True)
        (folder / "tool_cache.json").write_text("{}", encoding="utf-8")
        (folder / "metadata.json").write_text("{}", encoding="utf-8")
        return root, case

    def test_factorial_matrix_and_external_reference_budget(self):
        with TemporaryDirectory() as directory:
            root, case = self.fixture(directory)
            plan = make_plan(root, [case], factorial=True, validator_advisor=True, **self.options())
            verify_plan(root, plan, "fixture")
            self.assertEqual(tuple(plan["arms"]), FACTORIAL_ARMS)
            self.assertEqual([(acquisition(a), acceptance(a)) for a in FACTORIAL_ARMS],
                [("direct_fill","autonomous"),("cdea","autonomous"),
                 ("direct_fill","strict"),("cdea","strict")])
            budget = budget_envelope(plan)
            self.assertEqual(budget["maximum_model_requests"], 120)
            self.assertEqual(budget["maximum_charged_tools"], 80)
            self.assertEqual(budget["maximum_completion_tokens"], 66000)
            self.assertEqual(iteration_cap(plan), 20)
            config = native_case_config(root, plan, root / "reference", case)
            self.assertEqual(config["diagnosis"]["max_iterations"], 20)
            self.assertFalse(reference_plan(plan)["same_separate_budget_enforcement"])

    def test_acquisition_only_preserves_factorial_autonomous_pair(self):
        with TemporaryDirectory() as directory:
            root, case = self.fixture(directory)
            plan = make_plan(root, [case], acquisition_only=True, validator_advisor=True, **self.options())
            verify_plan(root, plan, "fixture")
            self.assertEqual(tuple(plan["arms"]), ACQUISITION_ARMS)
            self.assertEqual(budget_envelope(plan)["maximum_model_requests"], 60)
            self.assertEqual(budget_envelope(plan)["maximum_charged_tools"], 40)
            with self.assertRaises(ValueError):
                make_plan(root, [case], acquisition_only=True, factorial=True, **self.options())

    def test_current_strict_x_source_boundary_is_explicit(self):
        from snapshot_coverage_audit import x_construction_audit
        audit = x_construction_audit()
        self.assertFalse(audit["explicit_positive_coverage_constructor_found"])
        self.assertEqual({r["file"] for r in audit["constructors"]},
                         {"asrs_snapshot.py","asrs_scheduling.py","asrs_workload.py",
                          "asrs_runtime_faults.py","asrs_performance.py","asrs_component_effect.py"})

    def test_invalid_configuration_is_rejected_without_network(self):
        with TemporaryDirectory() as directory:
            root, case = self.fixture(directory)
            for bad in (dict(temperature=float("nan")), dict(tools=True), dict(models=0), dict(qwen=1)):
                with self.assertRaises(ValueError):
                    make_plan(root, [case], **(self.options() | bad))
            plan = make_plan(root, [case], **self.options())
            plan["settings"]["tools"] = 0
            with self.assertRaises(ValueError):
                verify_plan(root, plan, "fixture")

    def test_native_fingerprint_excludes_credentials_and_detects_code_change(self):
        with TemporaryDirectory() as directory:
            root, case = self.fixture(directory)
            native = root / "agents/cloudops_skill_agent"
            (native / "runtime").mkdir(parents=True)
            (native / "configs").mkdir()
            code = native / "runtime/core.py"
            code.write_text("original", encoding="utf-8")
            secret_config = native / "configs/model_configs.yaml"
            secret_config.write_text("not part of source fingerprint", encoding="utf-8")
            plan = make_plan(root, [case], **self.options())
            self.assertEqual(set(native_source_fingerprint(root)), {"runtime/core.py"})
            secret_config.write_text("different", encoding="utf-8")
            verify_plan(root, plan, "fixture")
            code.write_text("modified", encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_plan(root, plan, "fixture")

    def test_connection_preflight_redacts_values(self):
        args = SimpleNamespace(api_base=None, model="test-model")
        with patch.dict(os.environ, {}, clear=True):
            status = connection_status({"model":"test-model"}, None)
            self.assertFalse(status["configuration_validated"])
            self.assertFalse(status["provider_connectivity_tested"])
            with self.assertRaises(ValueError):
                model_configuration(args)
        with patch.dict(os.environ, {"RCA_API_BASE":"https://example.invalid/v1", "RCA_API_KEY":"fixture-value"}, clear=True):
            status = connection_status({"model":"test-model"}, None)
            self.assertTrue(status["configuration_validated"])
            self.assertNotIn("fixture-value", json.dumps(status))
            self.assertNotIn("example.invalid", json.dumps(status))
            for bad in ("https://secret@example.invalid", "http://example.invalid", "https://example.invalid?v=key"):
                with self.assertRaises(ValueError):
                    model_configuration(SimpleNamespace(api_base=bad, model="test-model"))

    def test_resume_skips_started_even_without_saved_result(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "run"
            plan = {"frozen": True}
            self.assertEqual(resume_boundary(output, plan, resume=False), set())
            append_event(output, {"event": "started", "case": "a", "arm": "b"})
            self.assertEqual(resume_boundary(output, plan, resume=True), {("a","b")})
            with self.assertRaises(ValueError):
                resume_boundary(output, {"frozen": False}, resume=True)
            session_error_path(output).write_text("[]", encoding="utf-8")
            self.assertEqual(session_error_path(output).name, "run_errors_session_0002.json")

    def test_resume_provider_binding_does_not_store_secret_or_endpoint(self):
        from experiment_execution import bind_endpoint
        with TemporaryDirectory() as directory:
            output = Path(directory)
            endpoint = "https://approved.example.invalid/v1"
            bind_endpoint(output, endpoint, resume=False)
            saved = (output / "provider_binding.json").read_text(encoding="utf-8")
            self.assertNotIn(endpoint, saved)
            self.assertEqual(len(json.loads(saved)["endpoint_sha256"]), 64)
            bind_endpoint(output, endpoint + "/", resume=True)
            with self.assertRaises(ValueError):
                bind_endpoint(output, "https://different.example.invalid/v1", resume=True)
            with self.assertRaises(FileExistsError):
                bind_endpoint(output, endpoint, resume=False)
            (output / "provider_binding.json").unlink()
            with self.assertRaises(ValueError):
                bind_endpoint(output, endpoint, resume=True)

    def test_research_source_bytes_are_frozen_even_without_commit_change(self):
        from run_development import research_source_fingerprint
        with TemporaryDirectory() as directory:
            research = Path(directory) / "research"
            runtime = research / "runtime"
            runtime.mkdir(parents=True)
            code = runtime / "validator.py"
            code.write_text("original", encoding="utf-8")
            archive = research / "pilots/evidence/archive.tar.xz"
            archive.parent.mkdir(parents=True)
            archive.write_bytes(b"archive")
            original = research_source_fingerprint(research)
            self.assertIn("runtime/validator.py", original)
            self.assertIn("pilots/evidence/archive.tar.xz", original)
            code.write_text("modified", encoding="utf-8")
            self.assertNotEqual(original, research_source_fingerprint(research))
            code.write_text("original", encoding="utf-8")
            self.assertEqual(original, research_source_fingerprint(research))
            archive.write_bytes(b"changed")
            self.assertNotEqual(original, research_source_fingerprint(research))

    def test_plan_rejects_changed_research_fingerprint(self):
        with TemporaryDirectory() as directory:
            root, case = self.fixture(directory)
            with patch("run_development.research_source_fingerprint", return_value={"runtime/validator.py":"before"}):
                plan = make_plan(root, [case], **self.options())
                verify_plan(root, plan, "fixture")
            with patch("run_development.research_source_fingerprint", return_value={"runtime/validator.py":"after"}):
                with self.assertRaisesRegex(ValueError,"Research runtime source"):
                    verify_plan(root, plan, "fixture")

    def test_model_accounting_distinguishes_missing_usage_and_provider_failure(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "model.jsonl"
            self.assertIsNone(model_accounting(path)["requests"])
            rows = [{"round": 1, "status": "received", "model": "fixture", "usage": {"prompt_tokens": 10, "completion_tokens": 3}},
                    {"round": 2, "status": "api_rejected", "http_status": 401}]
            path.write_text("\n".join(map(json.dumps,rows)), encoding="utf-8")
            summary = model_accounting(path)
            self.assertEqual(summary["requests"], 2)
            self.assertEqual(summary["provider_stop"], 401)
            self.assertEqual(summary["usage_missing_requests"], 1)
            self.assertEqual(summary["known_input_tokens"], 10)
            self.assertIsNone(summary["total_tokens"])

    def test_factorial_pair_denominators_do_not_require_other_arms(self):
        case = "boutique/admission/41"
        def row(arm, tools):
            return dict(status="accept", tools=tools, model_calls=5,
                        settings={"tools":20,"models":30,"acquisition":acquisition(arm)},
                        native_tool_steps=tools, ledger_automatic_reads=0,
                        x_only_block=False, gate_reason=None)
        a,b = FACTORIAL_ARMS[:2]
        report = summarize_records([case], {(case,a):row(a,5),(case,b):row(b,3)}, FACTORIAL_ARMS)
        self.assertEqual(report["complete_all_arm_cases"],0)
        self.assertEqual(report["factorial_comparison"][a+"->"+b]["paired_cases"],1)
        self.assertEqual(report["factorial_comparison"][a+"->"+b]["mean_right_minus_left_tools"],-2)

    def test_expanded_cohort_is_explicit_union(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"cohort.json"
            path.write_text(json.dumps({"schema":1,"purpose":"development_only_not_confirmatory_test",
                "cases":["boutique/admission/41"],"provenance":{
                "detailed_reads_this_development_sequence":["boutique/admission/41","boutique/scheduling/20"]}}),encoding="utf-8")
            cases,digest = load_expanded_cohort(path)
            self.assertEqual(cases,["boutique/admission/41","boutique/scheduling/20"])
            self.assertEqual(len(digest),64)


if __name__ == "__main__":
    unittest.main()
