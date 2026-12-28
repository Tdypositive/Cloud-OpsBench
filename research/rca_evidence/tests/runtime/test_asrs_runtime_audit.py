import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from asrs_runtime_audit import audit, summarize_events


class RuntimeAuditTest(unittest.TestCase):
    def event(self):
        marker = "sensitive_untrusted_marker"
        candidate = {"id": marker, "fault_object": marker}
        return {"asrs_policy": "graded_bounded", "round": 1, "draft": marker,
                "lead_candidate": candidate, "reviewed_candidate": candidate,
                "review_attempts": [{"prompt": marker}], "verdict": "supported",
                "asrs_decision": {"proposed": marker, "conditions": {marker: {
                    "B": "supported", "M": "supported", "L": "supported", "X": "unknown"}},
                    "decision": "abstain", "reason": "local_attribution_residual_uncertainty",
                    "terminal_status": "provisionally_resolved", "local_bml_candidates": [marker],
                    "unbound_known_rivals": [marker], "coverage_limits": [marker]},
                "runtime_plans": [{"selected": marker, "competition_gaps": {
                    "active": True, "coverage_read_available": False,
                    "rivals": [{"state": "unknown_no_validated_offer", "candidate": marker}]}}],
                "strict_followups": [{"status": "read", "action": {"tool": marker, "arguments": {"name": marker}},
                                      "receipt": marker}]}

    def test_allowlist_omits_raw_content(self):
        out = summarize_events([self.event()])
        self.assertNotIn("sensitive_untrusted_marker", json.dumps(out))
        last = out["last_review"]
        self.assertEqual(last["gate"]["lead_conditions"]["X"], "unknown")
        self.assertEqual(last["gate"]["terminal"], "provisionally_resolved")
        self.assertTrue(last["review_matches_lead"])
        self.assertEqual(last["plans"][0]["rival_states"], {"unknown_no_validated_offer": 1})
        self.assertEqual(last["automatic_reads"][0]["status"], "read")

    def test_stop_transitions_omit_raw_fields(self):
        event=self.event()
        marker="sensitive_untrusted_marker"
        event["stop_transitions"]=[{"action":"review","reason":"qualified_stable_evidence",
                                     "minimum_tools":0,"minimum_models":1,"draft":marker},
                                   {"action":marker,"reason":marker,"minimum_models":marker}]
        out=summarize_events([event])
        self.assertNotIn(marker,json.dumps(out))
        rows=out["last_review"]["stop_transitions"]
        self.assertEqual(rows[0],{"action":"review","reason":"qualified_stable_evidence",
                                  "minimum_tools":0,"minimum_models":1})
        self.assertEqual(rows[1]["action"],"other")
        self.assertIsNone(rows[1]["minimum_models"])

    def test_relation_state_counts_never_export_raw_witness(self):
        event=self.event()
        marker="sensitive_untrusted_marker"
        event["asrs_decision"]["rival_matrix"]=[
            {"candidate":marker,"relation_state":"unknown","stop_obligation":"blocking","witness":marker},
            {"relation_state":"historical","stop_obligation":"certificate_required"},
            {"relation_state":marker,"stop_obligation":marker}]
        out=summarize_events([event])
        self.assertNotIn(marker,json.dumps(out))
        gate=out["last_review"]["gate"]
        self.assertEqual(gate["relation_counts"],{"unknown":1,"historical":1,"other":1})
        self.assertEqual(gate["stop_obligation_counts"],{"blocking":1,"certificate_required":1,"other":1})

    def test_lead_source_summary_is_allowlisted_and_scope_bound(self):
        event = self.event()
        marker = "sensitive_untrusted_marker"
        event["asrs_conditions"] = [{"candidate":marker,"validator":"snapshot_startup",
            "link_limit":"secret_absence_not_independently_verified",
            "coverage_limits":["registry_attempt_history_not_complete",marker],
            "competition_scope_key":[marker],"next_checks":[{"arguments":marker}],
            "secret_retrieval_warning":True,
            "secret_context":{"template_warning_match":True,"secret_name":marker}},
            {"candidate":"other","validator":"snapshot_performance_context"}]
        out = summarize_events([event])
        self.assertNotIn(marker,json.dumps(out))
        summary = out["last_review"]["lead_source"]
        self.assertEqual(summary["validator_family"],"snapshot_startup")
        self.assertEqual(summary["link_limit"],"secret_absence_not_independently_verified")
        self.assertEqual(summary["known_coverage_limits"],["registry_attempt_history_not_complete"])
        self.assertTrue(summary["scope_bound"])
        self.assertEqual(summary["local_read_offers"],1)
        self.assertTrue(summary["secret_template_match"])
        event["asrs_conditions"][0]["validator"] = marker
        self.assertEqual(summarize_events([event])["last_review"]["lead_source"]["validator_family"],"other")
        event["asrs_conditions"].append(event["asrs_conditions"][0])
        self.assertIsNone(summarize_events([event])["last_review"]["lead_source"])

    def test_candidate_state_safe_counts_and_missing_state(self):
        event=self.event()
        marker="sensitive_untrusted_marker"
        self.assertIsNone(summarize_events([event])["last_review"]["candidate_state_summary"])
        event["candidate_state"]={"remaining":{"tools":4,"models":2},
            "candidates":[{"candidate":marker,"acquisition":"no_validated_offer","scope_key":[marker]},
                          {"candidate":"other","acquisition":"current_batch_reachable","conditions":{marker:marker}},
                          {"candidate":"third","acquisition":marker}]}
        event["runtime_plans"][0].update(planning_mode="alternative_recovery",alternative_reachable_batches=1)
        out=summarize_events([event])
        self.assertNotIn(marker,json.dumps(out))
        summary=out["last_review"]["candidate_state_summary"]
        self.assertEqual(summary["lead_acquisition"],"no_validated_offer")
        self.assertEqual(summary["acquisition_counts"],{"no_validated_offer":1,"current_batch_reachable":1,"other":1})
        self.assertEqual(summary["remaining_tools"],4)
        self.assertEqual(out["last_review"]["plans"][0]["planning_mode"],"alternative_recovery")

    def test_repeated_attempts_counted_across_drafts(self):
        event = self.event()
        out = summarize_events([event, event])
        self.assertEqual(out["review_round_count"], 2)
        self.assertEqual(out["repeated_automatic_action_attempts"], 1)

    def test_unrecognized_strings_never_exported(self):
        event = self.event()
        event["verdict"] = "sensitive_untrusted_marker"
        event["asrs_decision"]["reason"] = "sensitive_untrusted_marker"
        event["asrs_decision"]["conditions"]["sensitive_untrusted_marker"]["X"] = "sensitive_untrusted_marker"
        out = summarize_events([event])
        self.assertNotIn("sensitive_untrusted_marker", json.dumps(out))
        self.assertEqual(out["last_review"]["review_verdict"], "other")
        self.assertEqual(out["last_review"]["gate"]["lead_conditions"]["X"], "other")

    def test_absent_gate_and_legacy_plan_distinguished(self):
        out = summarize_events([{"asrs_policy":"graded_bounded", "runtime_plan":{"selected":None}}])
        self.assertIsNone(out["last_review"]["gate"])
        self.assertTrue(out["last_review"]["plans_partial"])
        self.assertIsNone(out["last_review"]["plans"][0]["coverage_read_available"])
        self.assertIsNone(summarize_events([])["last_review"])

    def test_missing_runs_are_not_abstentions(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            case = "boutique/service/1"
            (root/"plan.json").write_text(json.dumps({"assignments":[{"case":case,"arms":["direct_graded","cdea_graded"]}],"settings":{"tools":20,"models":30}}))
            path = root/case/"direct_graded"
            path.mkdir(parents=True)
            (path/"result.json").write_text(json.dumps({"case":case,"status":"abstain","tools":3,"model_calls":5}))
            (path/"reviews.json").write_text(json.dumps([self.event()]))
            report = audit(root)
            self.assertEqual(report["planned_runs"], 2)
            self.assertEqual(report["result_count"], 1)
            self.assertEqual(report["runs"][1]["native_status"], "missing")
            self.assertIsNone(report["runs"][1]["model_calls"])


if __name__ == "__main__":
    unittest.main()
