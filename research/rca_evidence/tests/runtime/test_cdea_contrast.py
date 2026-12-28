"""Independent checks of comparison opportunities vs actual evidence."""
import json
import unittest
from dataclasses import replace
from types import SimpleNamespace
from pydantic import BaseModel

from cdea import advice_decision, ranking_mode
from cdea_contrast import contrast_mode, observe
from evidence_ledger import EvidenceLedger
from native_cdea_acquisition import NativeCDEA
from native_semantic_acquisition import semantic_input_choices
from asrs_code_defect import listed_source_inquiries
from test_asrs_code_defect import add, listing, manifest
from test_cdea_dependency_plan import registry
import test_asrs_performance as samples


class Source(BaseModel):
    app_name: str
    file_path: str


def signal(ledger, app):
    sample = samples.PerformanceTest().numeric_sample()
    row = sample["alerts"][0]
    row["name"] = app
    row["evidence"][-1] = row["evidence"][-1].replace("app-p95", app+"-p95")
    add(ledger, "GetAlerts", {}, json.dumps(dict(sample, alert_count=1, alerts=[row])))


class ContrastTest(unittest.TestCase):
    def setUp(self):
        self.ledger = EvidenceLedger("example")
        self.reg = registry("GetAppYAML","DescribeResource","GetAlerts")
        self.reg["GetSourceCode"] = SimpleNamespace(args_schema=Source)

    def binding(self):
        signal(self.ledger, "target")
        plan, _ = NativeCDEA(self.ledger, SimpleNamespace(remaining=4), self.reg, None, {})._plan()
        return plan[1]

    def compare(self, checks, budget=4):
        decide = lambda: advice_decision("probe", checks, budget, contrast_ledger=self.ledger)
        with contrast_mode(False):
            old = decide()
        new = decide()
        self.assertEqual(old["pool"], new["pool"])
        self.assertEqual(old["nominal_plans"], new["nominal_plans"])
        self.assertEqual(old["policy_comparison"]["direct_fill"], new["policy_comparison"]["direct_fill"])
        return old, new

    def test_equivalent_identity_paths_and_exact_decision_metadata(self):
        checks = self.binding()
        for order in (checks, checks[::-1]):
            old, new = self.compare(order, 1)
            self.assertTrue(old["selected"].startswith("DescribeResource:"))
            self.assertTrue(new["selected"].startswith("GetAppYAML:"))
            self.assertEqual(new["contrast_priority"]["previous"], old["selected"])
            self.assertEqual(new["policy_comparison"]["cdea"], new["selected"])
            self.assertEqual(new["novel_nominal_slots"], [new["selected"]])
            self.assertEqual(new["nominal_calls_to_branch"], 1)
        self.assertEqual(len(self.ledger.entries), 1)

    def test_quota_invariant_contrast_preserves_legacy_and_material_tests(self):
        checks = self.binding()
        self.assertEqual(self.compare(checks, 0), self.compare(checks, 4))
        with ranking_mode("legacy"):
            self.assertNotIn("contrast_priority", self.compare(checks)[1])
        for field, values in [("decision_groups",checks[0].read_groups),
                              ("condition_groups",tuple((g,h,"M") for g,h in checks[0].read_groups)),
                              ("competition_groups",tuple((g,h,("left","right")) for g,h in checks[0].read_groups))]:
            altered = [replace(checks[0], **{field:values}), *checks[1:]]
            self.assertEqual(*self.compare(altered))

    def test_unavailable_or_identity_only_return_does_not_credit_configuration(self):
        checks = self.binding()
        new = self.compare(checks)[1]
        pref = new["contrast_priority"]
        check = next(c for c in checks if c.signature == new["selected"])
        add(self.ledger, check.tool, check.arguments, manifest("target","example"))
        read = dict(status="read", receipt=self.ledger.entries[-1])
        result = observe(self.ledger, check, read, pref)
        self.assertEqual(result["binding"], "supported")
        self.assertEqual(result["projected_dimensions"], [])
        add(self.ledger, check.tool, check.arguments, "", error="failed")
        for receipt in (read["receipt"], self.ledger.entries[-1]):
            self.assertEqual(observe(self.ledger, check, dict(read, receipt=receipt), pref),
                             {"status":"unverified_return"})

    def sources(self, target, bind=True):
        signal(self.ledger, target)
        for app in ("alpha","zeta"):
            if bind:
                add(self.ledger, "GetAppYAML", {"app_name":app}, manifest(app,"example"))
            add(self.ledger, "ListCodeFiles", {"app_name":app}, listing(app))
        return self.available()

    def available(self):
        return semantic_input_choices([], self.ledger, self.reg, 4,
            scoped_source_offers=listed_source_inquiries(self.ledger))[1]

    def test_comparative_source_batch_follows_bound_signal_and_not_name(self):
        for target in ("zeta","alpha"):
            self.ledger = EvidenceLedger("example")
            checks = self.sources(target)
            for order in (checks, checks[::-1]):
                old, new = self.compare(order, 2)
                self.assertIn('"alpha"', old["selected"])
                self.assertIn('"'+target+'"', new["selected"])
                self.assertEqual(new["nominal_calls_to_branch"], 2)
                self.assertFalse(new["nominal_completion"])
                self.assertEqual(new["contrast_priority"]["changed"], target=="zeta")

    def test_missing_binding_cannot_create_target_preference(self):
        self.assertEqual(*self.compare(self.sources("zeta", False)))

    def test_unreachable_or_partial_batch_never_wins(self):
        checks = self.sources("zeta")
        self.assertEqual(self.compare(checks, 1), self.compare(checks, 4))
        self.assertEqual(*self.compare(checks[:-1]))
        add(self.ledger, "GetSourceCode", {"app_name":"zeta","file_path":"main.go"}, "", error="failed")
        self.assertTrue(all(c.arguments["app_name"]=="alpha" for c in self.available()))


class EntryContrastTest(unittest.TestCase):
    def setUp(self):
        from test_incident_path_witness import tree, alert
        self.ledger = EvidenceLedger("example")
        self.reg = registry("GetErrorLogs", "GetAlerts", "GetServiceDependencies")
        rows = [json.loads(alert(name))["alerts"][0] for name in ("first", "second")]
        add(self.ledger, "GetAlerts", {}, json.dumps(dict(status="has_anomalies", alert_count=2, alerts=rows)))
        self.tree = tree("second", "├── left\n└── right")
        add(self.ledger, "GetServiceDependencies", {"service_name":"second"}, self.tree)
        for target in ("left", "right"):
            add(self.ledger, "GetAppYAML", {"app_name":target}, manifest(target,"example"))

    def positive(self, target):
        add(self.ledger, "GetErrorLogs", {"service_name":target,"namespace":"example"},
            json.dumps(dict(total_log_count=1, total_errors=1, patterns=[dict(count=1,sample="failed")])))

    def plan(self, enabled=True):
        from cdea_diagnostic_goals import diagnostic_question_plan
        audit = {}
        with contrast_mode(enabled):
            _, (_, checks, _) = diagnostic_question_plan(self.ledger, self.reg, 1, None, audit=audit)
        return checks[0].arguments["service_name"], audit

    def test_two_independent_targets_can_redirect_entry_log(self):
        self.positive("left")
        self.positive("right")
        self.assertEqual(self.plan(False), ("first", {}))
        entry, audit = self.plan()
        self.assertEqual(entry, "second")
        self.assertEqual(set(audit["entry_comparison"]["alternatives"][1]["targets"]), {"left","right"})
        add(self.ledger, "GetErrorLogs", {"service_name":"second","namespace":"example"}, "", error="failed")
        self.assertEqual(self.plan(), ("first", {}))

    def test_topology_alone_duplicate_effect_and_conflict_do_not_create_pair(self):
        self.assertEqual(self.plan(), ("first", {}))
        self.positive("left")
        self.positive("left")
        self.assertEqual(self.plan(), ("first", {}))
        self.positive("right")
        add(self.ledger, "GetServiceDependencies", {"service_name":"second"}, "conflicting")
        self.assertEqual(self.plan(), ("first", {}))
