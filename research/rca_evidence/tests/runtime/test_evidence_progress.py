"""Offline checks of the native CDEA projection and ASRS review boundary."""
import json
import unittest
from copy import deepcopy
from types import SimpleNamespace

import test_cdea_diagnostic_goals as goals
import test_asrs_source_only_stop as source
import test_incident_path_witness as paths
import asrs_incident_bounded_review as incident
from asrs_performance import performance_conditions, performance_proposals
from asrs_code_defect import code_conditions
from cdea_diagnostic_goals import diagnostic_questions, placement_offers
from native_progress import NativeProgress, NO_PROGRESS_INTERVAL
from code_semantic_review import prepare_packet, validate_response
from evidence_ledger import EvidenceLedger
from test_asrs_code_defect import add, manifest, listing


class ScopeProgress(unittest.TestCase):
    setUp = goals.PlacementQuestionTests.setUp

    def targets(self):
        return {p["fault_object"] for p in performance_proposals(self.ledger, observable=True)}

    def test_actual_acquisition_changes_prompt_and_proposals_without_promotion(self):
        fx = goals.NativeQuestionExecutionTests()
        fx.setUp()
        acq, calls = fx.executor()
        fx.run_acquisition(acq)
        self.assertEqual(len(calls), 2)
        self.ledger = acq.ledger
        self.assertIn("node/host-y", self.targets())
        self.assertIn("node/host-x", self.targets())
        for p in performance_proposals(self.ledger, observable=True):
            if p["fault_object"] == "node/host-y":
                c, _ = performance_conditions(self.ledger, p, observable=True)
                self.assertEqual(set(c.conditions.values()), {"unknown"})
        q, = diagnostic_questions(self.ledger)
        self.assertEqual(q["node_comparison"]["origins"]["node/host-y"], ["placement_of:app/demo"])
        self.assertIn("placement_of:app/demo", goals.diagnostic_question_prompt(self.ledger, compact=True))
        self.assertNotIn("node/host-y", {p["fault_object"] for p in performance_proposals(self.ledger)})

    def test_join_order_foreign_scope_renaming_and_conflict(self):
        add(self.ledger, "GetResources", self.labels, self.label_raw)
        raw = self.wide_raw.replace("host-y", "other-7")
        add(self.ledger, "GetResources", dict(self.wide, namespace="foreign"), raw)
        self.assertNotIn("node/other-7", self.targets())
        add(self.ledger, "GetResources", self.wide, raw)
        self.assertIn("node/other-7", self.targets())
        add(self.ledger, "GetResources", self.wide, self.wide_raw)
        self.assertEqual(self.targets(), {"node/host-x", "app/demo"})

    def test_cross_service_question_requires_same_window_and_distinct_targets(self):
        latency = "LATENCY_DEGRADATION [Slow Response] | increased"
        drop = "TRAFFIC_ANOMALY [Network Drop] | decreased"
        rows = [goals.signal("Service", "a", [latency, drop]), goals.signal("Service", "b", [latency])]
        for second, expected in [(rows[1], 2), (rows[0], 0), (dict(rows[1],
                time_range="2025-12-26 01:00:00 ~ 2025-12-26 01:01:00"), 0)]:
            ledger = EvidenceLedger("renamed")
            add(ledger, "GetAlerts", {}, json.dumps({"status":"has_anomalies",
                "alert_count":2, "alerts":[second, rows[0]]}))
            self.assertEqual(len(placement_offers(ledger)), expected)

    def test_unrelated_receipts_do_not_reset_question_or_trigger_a_read(self):
        acq = SimpleNamespace(ledger=self.ledger, registry=self.registry,
            tools=SimpleNamespace(remaining=50), _evaluated_local=lambda: [])
        progress = NativeProgress()
        show = lambda i: progress.question_guidance(i, acq)
        self.assertFalse(show(0))
        for i in range(1, NO_PROGRESS_INTERVAL+1):
            add(self.ledger, "GetSourceCode", {"app_name":"elsewhere", "file_path":str(i)}, str(i))
            self.assertEqual(bool(show(i)), i == NO_PROGRESS_INTERVAL)
        self.assertIn("neither requires nor blocks", show(i))
        self.assertEqual(len(progress.question_events), 2)
        add(self.ledger, "GetResources", self.labels, self.label_raw)
        self.assertFalse(show(i+1))
        add(self.ledger, "GetResources", self.wide, self.wide_raw)
        self.assertFalse(show(i+2))
        self.assertEqual(progress.question_events[-1]["since"], i+2)
        self.assertEqual(acq.tools.remaining, 50)


class MultiMechanism(unittest.TestCase):
    def setUp(self):
        self.fx = source.TerminalSourceAssessmentTests()
        self.fx.setUp()
        f = self.fx
        f.ledger = EvidenceLedger("boutique")
        add(f.ledger, "GetAppYAML", {"app_name":"demo"}, manifest())
        add(f.ledger, "ListCodeFiles", {"app_name":"demo"}, listing())
        for path, raw in [("main.go", "package demo\nfunc f() { for {} }\nfunc g() { time.Sleep(d) }"),
                          ("helper.go", "package demo")]:
            add(f.ledger, "GetSourceCode", {"app_name":"demo", "file_path":path}, raw)
        add(f.ledger, "GetAlerts", {}, paths.alert())
        for tool in ["GetErrorLogs", "GetRecentLogs"]:
            add(f.ledger, tool, {"namespace":"boutique","service_name":"demo"}, "{}")
        for name, tail in [("entry", "└── demo"), ("demo", "└── other")]:
            add(f.ledger, "GetServiceDependencies", {"service_name":name}, paths.tree(name, tail))
        f.c, f.i = code_conditions(f.ledger, {"root_cause":"code_busy_loop",
            "fault_object":"app/demo"}, observable=True)
        f.packet = prepare_packet(f.ledger, f.c, f.i, source_only=True)["packet"]
        self.rows = [dict(ref=3, status="mechanism_indicated", cause=cause,
                          line_start=line, line_end=line, reason="Check control flow.")
                     for line, cause in [(2,"code_busy_loop"), (3,"code_artificial_delay")]]
        self.rows.append(dict(ref=4, status="no_specific_mechanism", cause=None,
                              line_start=None, line_end=None, reason="Package only."))

    def review(self, rows):
        p = self.fx.packet
        return validate_response(p, dict(packet_id=p["packet_id"], files=rows, verdict="undetermined",
            selected_cause=None, effect_id=None, effect_quote=None, rationale="Source only."))

    def test_multiple_indications_count_files_once_and_never_accept(self):
        for rows in [self.rows, self.rows[::-1]]:
            r = self.review(rows)
            self.assertEqual(r["reviewed_source_count"], 2)
            self.assertEqual(len(r["code_indications"]), 2)
            grade = self.fx.assess(r)
            self.assertEqual(grade["grade"], "source_multiple_mechanisms_effect_unverified")
            self.assertFalse(grade["native_acceptance_authorized"])
            r["code_indications"][1]["source_span_sha256"] = "stale"
            self.assertIsNone(self.fx.assess(r))

    def test_missing_file_duplicate_mixed_status_and_bad_span_fail_closed(self):
        a, b, c = self.rows
        for rows in [[a,b], [a,a,c], [a,dict(c,ref=3),c], [dict(c,ref=3),a,c],
                     [a,dict(b,line_end=99),c], [a,dict(b,ref=True),c]]:
            self.assertIsNone(self.review(rows))

    def test_mixed_incident_requires_exhaustive_witness_bound_comparison(self):
        f = self.fx
        result = incident.acceptance_input(f.ledger, f.c, f.i, f.gate, f.plan,
            self.review(self.rows), f.reach, symptom="Requests time out")
        self.assertEqual(result["status"], "ready_for_incident_review")
        p = result["packet"]
        self.assertIn("alternative_checks", incident.review_prompt(p))
        check = dict(span_id=2, witness_id=1, reason="Compare conditional wait with unbounded loop.")
        r = dict(packet_id=p["packet_id"], verdict="incident_association_supported", witness_ids=[1],
                 material_alternative_present=False, rationale="Fixture.")
        self.assertIsNone(incident.validate_response(p, r))
        for checks in [[], [check,check], [dict(check,witness_id=2)], [dict(check,span_id=1)]]:
            self.assertIsNone(incident.validate_response(p, dict(r, alternative_checks=checks)))
        ok = incident.validate_response(p, dict(r, alternative_checks=[check]))
        ok["status"] = "structurally_valid_incident_assessment"
        self.assertTrue(incident.acceptance_qualified(p, ok))
        self.assertFalse(incident.acceptance_qualified(p, dict(ok, alternative_checks=[])))
        self.assertIsNone(incident.validate_response(p, dict(r, alternative_checks=[check],
                          material_alternative_present=True)))
        unknown = incident.validate_response(p, dict(r, verdict="undetermined", witness_ids=[],
                         alternative_checks=[], material_alternative_present=True))
        self.assertFalse(unknown["eligible_for_bounded_decision_study"])
        forged = deepcopy(p)
        forged["source_indications"][1]["line_start"] = 1
        self.assertFalse(incident.source_context_valid(forged))
