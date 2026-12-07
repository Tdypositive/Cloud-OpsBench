"""Unit tests for the extracted observation helpers and archive audit scope."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_runtime_imports import origin
from observation_helpers import (
    action_key, cluster_snapshot, decode_log, resource_type,
    REASON_SEPARATOR, SCHEDULING_EVENT,
)


class ObservationHelperTests(unittest.TestCase):
    def test_resource_identity(self):
        self.assertEqual(resource_type({"resource_type": "deploy"}), "deployments")
        self.assertIsNone(resource_type({"resource_type": 1}))
        self.assertEqual(resource_type({"resource_type": "services"}), "services")
        a = {"namespace": "default", "resource_type": "pod"}
        b = {"resource_type": "pods", "namespace": "default"}
        self.assertEqual(action_key("GetResources", a), action_key("GetResources", b))
        self.assertNotEqual(action_key("GetResources", a), action_key("DescribeResource", b))
        self.assertEqual(a["resource_type"], "pod")

    def test_cluster_snapshot_formats(self):
        data = {"node_count": 1, "nodes": [{"name": "n1", "labels": {}, "taints": []}]}
        expected = {"count": 1, "nodes": data["nodes"]}
        self.assertEqual(cluster_snapshot(json.dumps(data)), expected)
        self.assertEqual(cluster_snapshot(repr(data)), expected)
        self.assertEqual(decode_log("not a literal"), "not a literal")

    def test_invalid_cluster_snapshot(self):
        node = {"name": "n1", "labels": {}, "taints": []}
        for raw in ("invalid", "[]", json.dumps({"node_count": True, "nodes": [node]}),
                    json.dumps({"node_count": 2, "nodes": [node]}),
                    json.dumps({"node_count": 2, "nodes": [node, node]}),
                    json.dumps({"node_count": 1, "nodes": [{"name": "n1"}]})):
            with self.subTest(raw=raw):
                self.assertIsNone(cluster_snapshot(raw))

    def test_scheduling_event_patterns(self):
        raw = "  Warning  FailedScheduling  2m  default-scheduler  0/3 nodes are available: 1 node(s) had taint, 2 node(s) didn't match affinity."
        match = SCHEDULING_EVENT.search(raw)
        self.assertIsNotNone(match)
        self.assertEqual(match[1], "3")
        self.assertEqual(REASON_SEPARATOR.split(match[2]), [
            "1 node(s) had taint", "2 node(s) didn't match affinity."])
        self.assertIsNone(SCHEDULING_EVENT.search("Normal Scheduled 1m default-scheduler"))

    def test_archive_origin_outside_study(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            workspace = root / "rca-v31-runtime-fixture"
            runtime = root / "research" / "runtime"
            for relative in ("study/experiment/source.py",
                             "cloudopsbench_path_audit/audit_cold_start.py"):
                self.assertEqual(origin(workspace / relative, root, runtime, "study"),
                                 ("archive", relative))
            self.assertIsNone(origin(root / "unrelated.py", root, runtime, "study"))


if __name__ == "__main__":
    unittest.main()
