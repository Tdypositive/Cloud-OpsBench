"""Synthetic checks using the native argument schemas, without any live model."""
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from node_event_brief import BRIEF, LEGACY, compare_requests, shorten
from node_event_receipts import ROOT, classify, query


class DeliveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "agents/cloudops_skill_agent"))
        try:
            from tools.cloudops import create_k8s_tools, build_tool_registry
        finally:
            sys.path.pop(0)
        with TemporaryDirectory() as folder:
            (Path(folder) / "tool_cache.json").write_text("{}")
            cls.registry, cls.v2 = [
                build_tool_registry(create_k8s_tools(folder, fault_category=category))
                for category in (None, "code_defect")
            ]

    def key(self, registry=None, **kwargs):
        args = dict(namespace="ns", resource_type="pods") | kwargs
        return query(registry or self.registry, "ns", "GetResources", args)

    def test_alias_and_defaults(self):
        self.assertIsNotNone(self.key())
        self.assertEqual(self.key(), self.key(resource_type="po", output_wide=False))
        for changes in (dict(name="a"), dict(output_wide=True), dict(label_selector="k=v")):
            self.assertIsNotNone(self.key(**changes))
            self.assertNotEqual(self.key(), self.key(**changes))
        self.assertNotEqual(self.key(label_selector="k=v"), self.key(label_selector="k= v"))

    def test_fail_closed(self):
        for changes in (dict(namespace="other"), dict(namespace=None), dict(extra=False),
                        dict(label_selector="k="), dict(show_labels="true"), dict(resource_type="xyz"),
                        dict(output_wide=True, show_labels=True)):
            self.assertIsNone(self.key(**changes))

    def test_distinct_schemas(self):
        self.assertNotEqual(self.key(), self.key(self.v2))
        self.assertIsNone(self.key(output_yaml=True))
        self.assertIsNone(self.key(self.v2, label_selector="x=y"))
        self.assertIsNotNone(self.key(self.v2, resource_type="deploy", output_yaml=True))

    def test_scope(self):
        def describe(**kw):
            return query(self.registry, "ns", "DescribeResource", dict(resource_type="node", name="x") | kw)
        self.assertIsNotNone(describe())
        self.assertEqual(describe(), describe(resource_type="nodes", namespace="ns"))
        self.assertNotEqual(describe(), describe(name="y"))
        self.assertIsNone(describe(namespace="other"))
        self.assertIsNone(describe(name=""))

    def rows(self, specs):
        obs, actions = [], []
        for i, (kind, body, status) in enumerate(specs, 1):
            digest = sha256(body.encode()).hexdigest()
            args = dict(resource_type=kind, namespace="ns")
            obs.append(dict(step=i, tool="GetResources", status=status, observation=body,
                            arguments=args, observation_sha256=digest))
            actions.append(dict(ref=i, tool="GetResources", status=status, sha256=digest, origin="native"))
        return obs, actions

    def test_conflict_and_isolation(self):
        first, alias, other = ("pods", "a", "observed"), ("po", "a", "observed"), ("po", "b", "observed")
        c = classify(self.registry, "ns", *self.rows([first, alias, other, first]))
        self.assertEqual((c["different_wire"], c["beyond_legacy"], c["conflict_or_ambiguous"]), (1, 1, 2))
        self.assertEqual(classify(self.registry, "ns", *self.rows([first]))["same_receipt"], 0)

    def test_failure_and_integrity(self):
        rows, actions = self.rows([("po", "a", "error"), ("po", " ", "observed"), ("po", "a", "observed")])
        c = classify(self.registry, "ns", rows, actions)
        self.assertEqual((c["unusable"], c["same_receipt"]), (2, 0))
        rows[-1]["observation"] = "changed"
        with self.assertRaises(AssertionError):
            classify(self.registry, "ns", rows, actions)

    def test_only_renderer_prefix(self):
        receipt = "冲突\n" + LEGACY
        self.assertEqual(shorten(receipt), ("unchanged", receipt))
        old = LEGACY + receipt
        label, new = shorten(old)
        self.assertEqual(new, BRIEF + receipt)
        edit = (label, old, new)
        self.assertEqual(compare_requests([old], [edit[2]], [edit])["changed_requests"], 1)
        with self.assertRaises(AssertionError):
            compare_requests([old], [BRIEF], [edit])
        with self.assertRaises(AssertionError):
            compare_requests([old + old], [edit[2] + old], [edit])


if __name__ == "__main__":
    unittest.main()
