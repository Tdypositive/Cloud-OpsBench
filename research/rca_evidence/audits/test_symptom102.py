"""No network or model access."""
import unittest
from symptom102 import boundary, section, select, SymptomDagRegistry, REPO, registry, canonical

LOAD = dict(action_type="internal", action_name="SelectSymptom")
SUBMIT = dict(action_type="submit")
TOOL = dict(action_type="tool")


class Transitions(unittest.TestCase):
    def test_censored(self):
        self.assertEqual(boundary([LOAD],0), (1,"censored"))

    def test_second_selection_is_not_a_tool(self):
        self.assertEqual(boundary([LOAD,LOAD,TOOL],0), (2,"tool"))

    def test_submit_ends_window(self):
        self.assertEqual(boundary([LOAD,SUBMIT,TOOL],0), (1,"submit"))

    def test_selection_failure(self):
        bad = dict(LOAD,error="unknown")
        self.assertFalse(select(bad))
        self.assertEqual(boundary([bad,TOOL],0), (0,"invalid"))

    def test_unknown_internal(self):
        self.assertEqual(boundary([dict(LOAD,action_name="other"),TOOL],0), (0,"invalid"))

    def test_graph_requires_full_section(self):
        skills = SymptomDagRegistry.load(REPO/"agents/cloudops_skill_agent/harness/skills/boutique",
                                         expected_system="boutique")
        a,b = list(skills.dags)[:2]
        self.assertNotIn(section(a), section(None))
        self.assertNotIn(section(a), section(b))
        self.assertIn("Node Details:", section(a))

    def test_scope_and_parameters(self):
        reg = registry(("admission","19"))
        args = dict(namespace="boutique",resource_type="pods")
        def key(d):
            return canonical("GetResources", d, reg, "boutique")
        self.assertIsNotNone(key(args))
        self.assertEqual(key(args),key(dict(reversed(list(args.items())))))
        self.assertNotEqual(key(args),key(dict(args,name="other")))
        self.assertIsNone(key(dict(args,namespace="elsewhere")))
