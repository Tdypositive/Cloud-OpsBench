import unittest
from object_counterexamples import mentions, target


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
