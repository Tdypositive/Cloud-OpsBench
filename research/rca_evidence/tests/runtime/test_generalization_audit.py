"""Check the audit detects deliberately planted shortcuts and isolation probes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from generalization_audit import audit, inspect_source
from diagnostic_isolation_probe import metadata_canary, guarded_completion, verify_isolation, CANARY


class GeneralizationAuditTest(unittest.TestCase):
    def test_current_local_source_graph_tripwires(self):
        report=audit()
        self.assertTrue(report["passed"],json.dumps(report["findings"],ensure_ascii=False))
        self.assertGreaterEqual(report["module_count"],16)
        self.assertTrue(report["external_or_restored_dependencies"])

    def test_native_comparison_entry_points_are_scanned(self):
        report = audit()
        required = {"native_cdea_acquisition", "native_semantic_acquisition",
                    "comparison_opportunities"}
        self.assertTrue(required <= set(report["scanned_modules"]),
                        sorted(required - set(report["scanned_modules"])))

    def test_planted_shortcut_in_native_entry_detected(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "native_cdea_acquisition.py").write_text(
                'if case_id == 25: value = "known"\n', encoding="utf-8")
            report = audit(root)
            self.assertFalse(report["passed"])
            self.assertTrue(any(
                item["file"] == "native_cdea_acquisition.py"
                for item in report["findings"]))

    def test_planted_case_identity_and_label_shortcuts_detected(self):
        examples=(
            'if case_id == 25: return_value = "known"',
            'value = metadata["ground_truth"]',
            'from evaluation import evaluate_case',
            'path = "benchmark/boutique/service/25"',
            'value = "checkoutservice"',
            'value = __import__("unknown")',
        )
        for source in examples:
            with self.subTest(source=source):
                self.assertTrue(inspect_source(source,"planted.py")[0])
        self.assertFalse(inspect_source('"""No case_id or ground_truth."""\nvalue = "service_protocol_mismatch"\n',"mechanism.py")[0])

    def test_metadata_canary_changes_memory_not_files(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            case=root/"case"
            case.mkdir()
            meta=case/"metadata.json"
            original={"namespace":"demo","query":"unavailable","result":{"root_cause":"original"}}
            meta.write_text(json.dumps(original),encoding="utf-8")
            with metadata_canary(case) as report:
                data=json.loads(meta.read_text(encoding="utf-8"))
                self.assertEqual(data["result"]["root_cause"],CANARY)
                self.assertEqual(data["query"],"unavailable")
                completion=guarded_completion(lambda **kwargs:"ok",report)
                self.assertEqual(completion(messages=[{"content":"unavailable"}]),"ok")
            self.assertEqual(json.loads(meta.read_text(encoding="utf-8")),original)
            self.assertEqual(verify_isolation(report)["prompt_requests"],1)

    def test_label_access_and_prompt_leak_tripwires_are_active(self):
        with TemporaryDirectory() as directory:
            root=Path(directory)
            case=root/"case"
            case.mkdir()
            label=root/"process-label"
            label.mkdir()
            (label/"truth.json").write_text("{}",encoding="utf-8")
            with metadata_canary(case) as report:
                with self.assertRaises(PermissionError):
                    (label/"truth.json").read_text()
                completion=guarded_completion(lambda **kwargs:None,report)
                with self.assertRaises(AssertionError):
                    completion(messages=[{"content":CANARY}])
                self.assertEqual(report["label_read_attempts"],1)
            with self.assertRaises(ValueError):
                verify_isolation(report)


if __name__ == "__main__":
    unittest.main()
