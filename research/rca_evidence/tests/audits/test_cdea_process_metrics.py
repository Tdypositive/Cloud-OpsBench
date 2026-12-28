"""Run via python -m unittest discover -s research/rca_evidence/tests/audits -p test_cdea_process_metrics.py."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from cdea_process_metrics import BASE, EXP, audit_actions, blind, online_windows, posthoc, rate, summarize


def read(ref, effect="no_tracked_diagnostic_effect", **kw):
    return dict(ref=ref, origin="automatic", status="observed", effect=effect, candidate_change=[],
                declared_obligations=[], basis_refs=[], verified_shadow_rounds=[3],
                raw_exposure_rounds=[3], model_citation_rounds=[], identical_native_reuse_rounds=[]) | kw


def archive():
    rows, labels = [], []
    for case, first, second in (("a", 2, 1), ("b", 1, None), ("c", None, 2)):
        for arm, rank in [(BASE, first), (EXP, second)]:
            rows.append(dict(case=case, arm=arm, top3=[{}, {}], receipts=[]))
            labels.append(dict(case=case, arm=arm, exact_pair_rank=rank, official={"JRA": int(rank == 1)}))
    return (dict(plan_id="sealed", label_reads=0, provider_calls=0, rows=rows),
            dict(plan_id="sealed", unchanged_scorer=True, no_reuse_in_diagnosis=True, rows=labels))


class ProcessMetrics(unittest.TestCase):
    def test_actual_use_is_not_citation_and_not_exposure(self):
        reads = [read(-1, "candidate_or_relation_change"), read(-2, "other", basis_refs=[-1]),
                 read(-3, "receipt_bound_conflict", model_citation_rounds=[3]),
                 read(-4, "repeat", model_citation_rounds=[1]), read(-5, status="error")]
        actions = list(audit_actions(reads))
        self.assertTrue(actions[0]["later_action_basis"])
        self.assertFalse(actions[0]["citation"])
        self.assertFalse(actions[2]["later_action_basis"])
        self.assertFalse(actions[3]["citation"])
        summary = summarize(actions)
        self.assertEqual(summary["evidence_acquisition"], rate(1, 5))
        self.assertEqual(summary["model_reference"], rate(1, 4))
        self.assertEqual(summary["executed_action_reference"], rate(1, 4))
        self.assertEqual(summary["no_measured_contribution"], rate(1, 5))
        self.assertEqual((summary["unknown"], summary["unavailable"]), (1, 1))

    def test_identity_and_receipt_are_both_required_for_target_credit(self):
        target = ["mechanism", "app/service"]
        anon = ["other_canonical_type", "namespace/other"]
        change = dict(before="conflict", after="refuted", axis="M", refs=[-1], change=target)
        receipt = read(-1, declared_obligations=[[target, "M"], [target, "M"], [target, "L"], [anon, "M"]],
                       candidate_change=[change, dict(change, change=anon), dict(change, axis="L", refs=[7])])
        summary = summarize(list(audit_actions([receipt])))
        self.assertEqual(summary["declared_target_closure_yield"], rate(1, 2))
        self.assertEqual(summary["excluded_identity_or_axis"], 1)
        self.assertIsNone(summary["gap_resolution"])
        with self.assertRaises(ValueError):
            list(audit_actions([receipt, receipt]))

    def test_reopened_and_withdrawn_gaps_not_closed_or_counted_twice(self):
        delta = dict(added=["x", "y"], changes=[["x", "B", None, "supported"]])
        action = dict(ref=-1, origin="cdea", status="observed", delta=delta)
        update = dict(added=[], changes=[["x", "M", "unknown", "supported"],
                                          ["x", "M", "supported", "conflict"]])
        state = dict(A=[action], V={"x": dict(B="supported", M="conflict", L="refuted", X="unknown")},
                     local_candidate_comparisons=[])
        out = online_windows(dict(state=state, semantic_updates=[update]))
        self.assertEqual(out["gap_resolution"], rate(1, 7))
        self.assertEqual(out["withdrawn_gaps"], 4)
        self.assertIsNone(out["candidate_distinction"]["rate"])

    def test_local_contrast_counts_pairs_not_axes_or_single_sided_support(self):
        contrast = dict(condition="M", supported="x", refuted="y", positive_refs=[-1], negative_refs=[8])
        pairs = [dict(candidates=["x", "y"], contrasts=[contrast, dict(contrast, condition="L")]),
                 dict(candidates=["x", "z"], contrasts=[])]
        action = dict(ref=-1, origin="cdea", status="observed", delta=dict(added=[], changes=[]))
        state = dict(A=[action], V={}, local_candidate_comparisons=pairs)
        out = online_windows(dict(state=state, semantic_updates=[]))
        self.assertEqual(out["candidate_distinction"], rate(1, 2))
        self.assertEqual(out["distinction_with_automatic_witness"], rate(1, 2))

    def test_between_arm_not_before_and_after(self):
        data, labels = archive()
        result = posthoc(data, labels)
        diff = result["between_arms_baseline_to_cdea"]
        self.assertEqual(diff["rank_improvement_before_minus_after"], [1, None, None])
        self.assertEqual(diff["corrected"], rate(1, 2))
        self.assertEqual(diff["regressed"], rate(1, 1))
        self.assertEqual((diff["entered"], diff["exited"]), (1, 1))
        self.assertEqual(result["by_arm"][EXP]["coverage"], rate(2, 3))
        self.assertIsNone(result["within_cdea_pre_read_to_final"])
        data["rows"][1]["pre_read_top3"] = [{}, {}]
        labels["rows"][1]["pre_read_exact_pair_rank"] = 2
        result = posthoc(data, labels)
        self.assertEqual(result["missing_pre_read_snapshots"], 2)
        self.assertEqual(result["within_cdea_pre_read_to_final"]["corrected"], rate(1, 1))

    def test_reject_overlay_mismatch_and_invalid_rank(self):
        data, labels = archive()
        for bad in [dict(labels, plan_id="another"), dict(labels, rows=labels["rows"][:-1]),
                    dict(labels, unchanged_scorer=False), dict(labels, rows=labels["rows"] * 2)]:
            with self.assertRaises(ValueError):
                posthoc(data, bad)
        for bad_rank in [0, -1, 3, True, 1]:
            labels["rows"][0]["exact_pair_rank"] = bad_rank
            with self.assertRaises(ValueError):
                posthoc(data, labels)

    def test_cli_no_overlay_in_blind_mode_or_output_private_fields(self):
        data, labels = archive()
        data["rows"][1]["receipts"] = [read(-1, private="NOT_EXPORTED")]
        with TemporaryDirectory() as d:
            findings, scores = Path(d)/"blind.json", Path(d)/"overlay.json"
            findings.write_text(json.dumps(data))
            scores.write_text(json.dumps(labels))
            cmd = [sys.executable, str(Path(__file__).resolve().parents[2] / "audits/diagnosis/cdea_process_metrics.py")]
            out = subprocess.check_output(cmd + ["blind", findings])
            self.assertNotIn(b"NOT_EXPORTED", out)
            self.assertIsNone(json.loads(out)[BASE]["summary"]["evidence_acquisition"]["rate"])
            self.assertNotEqual(subprocess.run(cmd + ["blind", findings, scores],
                                               capture_output=True).returncode, 0)
            self.assertEqual(json.loads(subprocess.check_output(cmd + ["posthoc", findings, scores])),
                             posthoc(data, labels))
        with self.assertRaises(ValueError):
            blind(dict(data, label_reads=1))


if __name__ == "__main__":
    unittest.main()
