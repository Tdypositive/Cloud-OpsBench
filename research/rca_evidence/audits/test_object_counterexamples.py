import unittest
from object_counterexamples import mentions, target, split_point


class Objects(unittest.TestCase):
    def test_names_are_not_substrings(self):
        self.assertTrue(mentions("source = n.1: ok","node/n.1"))
        for value in ("n.11","n.1-test","my-n.1","nx1"):
            self.assertFalse(mentions(value,"node/n.1"))
        self.assertFalse(mentions("n.1","n.1"))

    def test_target_requires_resource_kind(self):
        self.assertTrue(target(dict(resource_type="nodes",name="x"),"node/x"))
        self.assertFalse(target(dict(resource_type="pods",name="x"),"node/x"))
        self.assertFalse(target(dict(namespace="x"),"namespace/x"))
        self.assertTrue(target(dict(label_selector="app=x"),"app/x"))
        self.assertFalse(target(dict(label_selector="app=xy"),"app/x"))

    def test_earliest_split(self):
        a = [("tool", "a", "obs")]
        for k, label in enumerate(["tool", "arguments", "return"]):
            b = list(a[0])
            b[k] = "new"
            self.assertEqual(split_point(a+a, a+[tuple(b)]), dict(step=2,change=label))
        self.assertEqual(split_point(a,a+a)["change"],"length")
