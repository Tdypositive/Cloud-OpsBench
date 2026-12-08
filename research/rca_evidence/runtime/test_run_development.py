"""Development planning and paired accounting tests; no model or label access."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from run_development import ARMS, FOUR_ARMS, acquisition, acceptance, load_cohort, make_plan, verify_plan, summarize_records, arm_record, scored_outcomes


class DevelopmentTest(unittest.TestCase):
    def test_cohort_has_explicit_development_only_scope(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "cohort.json"
            path.write_text(json.dumps({"schema": 1, "purpose": "development_only_not_confirmatory_test",
                                        "cases": ["boutique/admission/41"]}), encoding="utf-8")
            cases, digest = load_cohort(path)
            self.assertEqual(cases, ["boutique/admission/41"])
            self.assertEqual(len(digest), 64)
            path.write_text(json.dumps({"schema": 1, "purpose": "confirmatory_test",
                                        "cases": ["boutique/admission/41"]}), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_cohort(path)

    def test_plan_freezes_explicit_cases_and_fingerprints(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            case = root / "benchmark/boutique/admission/41"
            case.mkdir(parents=True)
            (case / "tool_cache.json").write_text("{}", encoding="utf-8")
            (case / "metadata.json").write_text("not parsed during planning", encoding="utf-8")
            options = dict(model="fixture", temperature=0.6, qwen=False, tools=20, models=30,
                           diagnostic_tokens=550, review_tokens=550, seed=7, code_revision="abc")
            cases = ["boutique/admission/41"]
            plan = make_plan(root, cases, **options)
            self.assertEqual(make_plan(root, cases, **options), plan)
            self.assertEqual(set(plan["assignments"][0]["arms"]), set(ARMS))
            verify_plan(root, plan, "abc")
            four = make_plan(root, cases, include_cdea_ablation=True, **options)
            self.assertEqual(tuple(four['arms']), FOUR_ARMS)
            verify_plan(root, four, 'abc')
            self.assertEqual(acquisition('bml_direct_fill'), 'direct_fill')
            self.assertEqual(acceptance('bml_direct_fill'), 'bml_ablation')
            with self.assertRaises(ValueError):
                verify_plan(root, plan, "different")
            (case / "tool_cache.json").write_text('{"changed": true}', encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_plan(root, plan, "abc")

    def test_observable_matrix_frozen_six_arms_and_shared_advisor(self):
        from run_development import OBSERVABLE_ARMS, contrasts
        with TemporaryDirectory() as directory:
            root = Path(directory)
            case = root / "benchmark/boutique/admission/41"
            case.mkdir(parents=True)
            (case / "tool_cache.json").write_text("{}")
            (case / "metadata.json").write_text("{}")
            options = dict(model="fixture",temperature=0.6,qwen=False,tools=20,models=30,
                diagnostic_tokens=550,review_tokens=550,seed=7,code_revision="abc",observable_factorial=True)
            with self.assertRaises(ValueError):
                make_plan(root,["boutique/admission/41"],**options)
            plan=make_plan(root,["boutique/admission/41"],validator_advisor=True,**options)
            verify_plan(root,plan,"abc")
            self.assertEqual(tuple(plan["arms"]),OBSERVABLE_ARMS)
            self.assertEqual(acquisition("direct_observable"),"direct_fill")
            self.assertEqual(acceptance("cdea_observable"),"observable_sufficient")
            self.assertIn(("cdea_graded","cdea_observable"),contrasts(OBSERVABLE_ARMS))
            del plan["advisor_model"]
            with self.assertRaises(ValueError):
                verify_plan(root,plan,"abc")

    def test_observable_report_rejects_unqualified_native_accept(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)
            case="boutique/admission/41"
            gate={"acceptance_policy":"observable_sufficient","decision":"accept","proposed":"h",
                  "conditions":{"h":dict(B="supported",M="supported",L="supported",X="unknown")},
                  "qualification":"observable_local_attribution_not_global_exclusion",
                  "terminal_status":"resolved_observable_local","observable_competition":{"qualified":False}}
            rows={"result":{"case":case,"status":"accept","predictions":[{}],"tools":1,"model_calls":2,
                           "settings":{"tools":20,"models":30,"acquisition":"cdea"}},
                  "reviews":[{"asrs_decision":gate}],"ledger":[{"step":1}],
                  "trace":{"steps":[{"action_type":"tool"}]}}
            for name,value in rows.items():
                (path/(name+".json")).write_text(json.dumps(value))
            with self.assertRaises(ValueError):
                arm_record(path,"cdea_observable",case)

    def test_summary_does_not_drop_missing_pairs_or_claim_accuracy(self):
        def row(status, tools, *, x=False):
            return dict(status=status, tools=tools, model_calls=6, settings={"tools": 20, "models": 30},
                        native_tool_steps=tools - 1, ledger_automatic_reads=1,
                        x_only_block=x, gate_reason=None)
        a, b = "boutique/admission/41", "boutique/admission/42"
        records = {(a, "historical"): row("accept", 4), (a, "strict"): row("abstain", 5, x=True),
                   (a, "bml_ablation"): row("accept", 5), (b, "historical"): row("accept", 4)}
        result = summarize_records([a, b], records)
        self.assertEqual(result["complete_three_arm_cases"], 1)
        self.assertEqual(result["arms"]["strict"]["missing"], 1)
        self.assertEqual(result["arms"]["strict"]["x_only_abstentions"], 1)
        self.assertEqual(result["paired_transitions"]["strict"]["status_pairs"], {"accept->abstain": 1})
        self.assertEqual(result["paired_transitions"]["strict"]["mean_paired_tool_delta"], 1)
        self.assertEqual(result["arms"]["bml_ablation"]["accept_rate_planned_lower_bound"], 0.5)

    def test_acquisition_pair_survives_missing_other_arms(self):
        case = "boutique/scheduling/20"
        def row(strategy, tools):
            return dict(status="accept", tools=tools, model_calls=5,
                        settings={"tools": 20, "models": 30, "acquisition": strategy},
                        native_tool_steps=3, ledger_automatic_reads=1, x_only_block=False, gate_reason=None)
        records = {(case, "bml_ablation"): row("cdea", 4), (case, "bml_direct_fill"): row("direct_fill", 6)}
        result = summarize_records([case], records, FOUR_ARMS)
        self.assertEqual(result["complete_all_arm_cases"], 0)
        self.assertEqual(result["acquisition_comparison"]["paired_cases"], 1)
        self.assertEqual(result["acquisition_comparison"]["mean_cdea_minus_direct_fill_tools"], -2)
        records[(case, "bml_direct_fill")]["settings"]["tools"] = 30
        with self.assertRaises(ValueError):
            summarize_records([case], records, FOUR_ARMS)

    def test_planned_denominator_and_selective_accuracy(self):
        cases = ["a", "b", "c", "d", "e"]
        statuses = {("a", "historical"): "accept", ("b", "historical"): "accept",
                    ("c", "historical"): "abstain", ("d", "historical"): "accept",
                    ("a", "strict"): "abstain"}
        scores = {("a", "historical"): {"JRA": 1}, ("b", "historical"): {"JRA": 0},
                  ("c", "historical"): {"JRA": 0}, ("a", "strict"): {"JRA": 0}}
        result = scored_outcomes(cases, ("historical", "strict"), scores, statuses)
        row = result["arms"]["historical"]
        self.assertEqual(row["outcome_counts"], dict(correct_accept=1, wrong_accept=1,
                         not_accepted=1, accepted_unscored=1, missing_run=1))
        self.assertEqual(row["jra_planned_lower_bound"], 0.2)
        self.assertEqual(row["jra_planned_upper_bound"], 0.6)
        self.assertEqual(row["accept_coverage_planned"], 0.6)
        self.assertEqual(row["accepted_accuracy_scored_only"], 0.5)
        self.assertEqual(result["outcome_transitions_all_planned"]["historical->strict"]["correct_accept->not_accepted"], 1)
        scores[("a", "strict")]["JRA"] = 1
        with self.assertRaises(ValueError):
            scored_outcomes(cases, ("historical", "strict"), scores, statuses)

    def test_report_rejects_nonqualified_strict_accept(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            case = "boutique/admission/41"
            rows = {
                "result": {"case": case, "status": "accept", "predictions": [{}], "tools": 1,
                           "model_calls": 2, "settings": {"tools": 20, "models": 30}},
                "reviews": [{"asrs_decision": {"acceptance_policy": "strict", "decision": "accept",
                            "proposed": "h", "conditions": {"h": dict(B="supported", M="supported", L="supported", X="unknown")}}}],
                "ledger": [{"step": 1}],
                "trace": {"steps": [{"action_type": "tool"}]},
            }
            for name, value in rows.items():
                (path / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")
            with self.assertRaises(ValueError):
                arm_record(path, "strict", case)


if __name__ == "__main__":
    unittest.main()
