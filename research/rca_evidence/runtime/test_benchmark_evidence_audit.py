"""Cache inventory tests: source opportunities are not evidence conclusions."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from asrs_snapshot import event_age_interval, latest_observed
from benchmark_evidence_audit import audit, source_families, listed_code_exists, requirement_available


def key(tool, **args):
    return tool + ":" + json.dumps(args)


class SourceAuditTest(unittest.TestCase):
    def test_empty_errors_and_filtered_queries_are_not_inventory(self):
        cache = {
            key("GetResources", resource_type="resourcequota", name="", namespace="demo"): "No resources found",
            key("GetResources", resource_type="serviceaccounts", name="", namespace="demo"): "NAME SECRETS AGE\n",
            key("GetResources", resource_type="pods", namespace="demo", label_selector="app=a"): "NAME READY\np 1/1",
            key("GetResources", resource_type="deployments", name="", namespace="demo"): "NAME READY\napp 0/1",
            key("DescribeResource", resource_type="replicasets", name="app-rs", namespace="demo"):
                "Name: app-rs\nWarning FailedCreate exceeded quota: q, requested: pods=1",
        }
        families, counts = source_families(cache)
        self.assertEqual(families, {"deployment_inventory", "replicaset_detail", "failed_create", "quota_rejection"})
        self.assertEqual(counts["quota_inventory:unknown"], 1)
        self.assertEqual(counts["account_inventory:unknown"], 1)
        self.assertFalse(requirement_available("account_inventory", families))
        self.assertFalse(requirement_available("execution_link", families))

    def test_quota_sources_are_only_opportunities(self):
        cache = {
            key("GetResources", resource_type="resourcequota", name="", namespace="demo"): "NAME AGE REQUEST\nq 2m pods:1/1",
            key("DescribeResource", resource_type="resourcequota", name="q", namespace="demo"): "Name: q\nNamespace: demo\npods 1 1",
            key("GetResources", resource_type="serviceaccounts", name="", namespace="demo"): "NAME SECRETS AGE\napp 0 2m",
        }
        families, _ = source_families(cache)
        self.assertTrue(requirement_available("quota", families))
        self.assertTrue(requirement_available("account_inventory", families))
        self.assertNotIn("attempt_coverage", families)

    def test_audit_ignores_labels_and_reports_unmapped_requirements(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            case = root / "benchmark/boutique/admission/1"
            case.mkdir(parents=True)
            (case / "metadata.json").write_text("not even valid JSON", encoding="utf-8")
            (case / "tool_cache.json").write_text(json.dumps({
                key("GetAppYAML", app_name="app"): "kind: Deployment",
            }), encoding="utf-8")
            rules = root / "rules.json"
            rules.write_text(json.dumps({"rules": [{"id": "r", "support": [{"requires": ["workload_config"]}],
                "refute": [{"requires": ["execution_link"]}], "attribution": [{"requires": ["workload_config", "event_link"]}]}]}),
                encoding="utf-8")
            report = audit(root, rules)
            self.assertEqual(report["groups"]["boutique/admission"]["cases"], 1)
            self.assertEqual(report["unmapped_requirements"], ["execution_link"])
            self.assertEqual(report["groups"]["all"]["rule_stage_opportunities"], {"r:support": 1})
            self.assertEqual(report["read_errors"], [])

    def test_listed_code_exists_does_not_follow_outside_paths(self):
        with TemporaryDirectory() as directory:
            case = Path(directory)
            app = case / "code/app"
            app.mkdir(parents=True)
            (case / "secret.txt").write_text("outside", encoding="utf-8")
            cache = {key("ListCodeFiles", app_name="app"): {"files": [{"path": "../../secret.txt"}]}}
            self.assertFalse(listed_code_exists(case, cache))
            (app / "main.py").write_text("pass", encoding="utf-8")
            cache[key("ListCodeFiles", app_name="app")]["files"].append({"path": "main.py"})
            self.assertTrue(listed_code_exists(case, cache))


class TemporalEvidenceTest(unittest.TestCase):
    def test_relative_ages_are_conservative(self):
        self.assertEqual(event_age_interval("Warning FailedCreate 1m20s (x4 over 2m) replicaset-controller"), [79, 81])
        self.assertEqual(event_age_interval("Warning FailedCreate 20s replicaset-controller"), [19, 21])
        self.assertIsNone(event_age_interval("Warning FailedCreate 10s1m replicaset-controller"))
        self.assertIsNone(event_age_interval("Warning FailedCreate error"))

    def test_unknown_or_overlapping_ages_do_not_establish_order(self):
        events = [{"last_displayed_age_seconds": age}
                  for age in ([99, 101], [19, 21], [20, 22], None)]
        recent = latest_observed(events)
        self.assertEqual(recent, events[1:])
        self.assertTrue(events[0]["definitely_older_than_an_observed_rejection"])
        self.assertTrue(all(not e["definitely_older_than_an_observed_rejection"] for e in recent))


if __name__ == "__main__":
    unittest.main()
