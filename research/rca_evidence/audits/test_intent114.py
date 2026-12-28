import json
import unittest
from intent114 import inspect_text, matches, source


class TimingAndScope(unittest.TestCase):
    node=("DescribeResource",json.dumps(dict(resource_type="nodes",name="host-a")))

    def test_topic_is_not_name(self):
        self.assertEqual(inspect_text("Inspect node events",self.node),{"topic","node_events"})

    def test_distinct_name(self):
        for s in ("host-a2","host-a.b","other-host-a","host-a-1"):
            self.assertNotIn("scoped",inspect_text("Query node "+s,self.node))

    def test_scope(self):
        self.assertIn("scoped",inspect_text("Inspect node host-a.",self.node))
        self.assertIn("tool_named",inspect_text("Use DescribeResource to check host-a",self.node))

    def test_no_stitching(self):
        self.assertNotIn("scoped",matches(["Check nodes.","host-a is unhealthy."],self.node))
        self.assertNotIn("scoped",matches(["Check nodes. host-a failed."],self.node))

    def test_past_or_negative(self):
        for s in ("Already checked node host-a","Do not check node host-a","No need to inspect node host-a"):
            self.assertNotIn("topic",inspect_text(s,self.node))

    def test_empty(self):
        self.assertFalse(matches([],self.node))
        self.assertFalse(inspect_text(None,self.node))

    def test_argumentless(self):
        self.assertEqual(inspect_text("Call GetAlerts to check health",("GetAlerts","{}")),
                         {"topic","zero_arg","tool_word"})

    def test_nonbaseline(self):
        self.assertEqual(source(dict(native=dict(cdea=False,asrs=False,native_entry="native"))),"baseline")
        self.assertEqual(source(dict(cdea=True,asrs=False)),"cdea")
        self.assertEqual(source(dict(cdea=False,asrs=False)),"disabled_unconfirmed")
        self.assertEqual(source({}),"unknown")
        self.assertEqual(source(dict(fixture=True,cdea=False,asrs=False,native_entry="native")),"unknown")


class Typed(unittest.TestCase):
    def test_literal(self):
        from intent114 import typed_calls
        self.assertEqual(typed_calls('Read({"id":"a"}) and Info: {}',["Read","Info"]),
                         [("Read",{"id":"a"}),("Info",{})])

    def test_unknown_or_incomplete(self):
        from intent114 import typed_calls
        for s in ('Other({})','Read({','Read(args)','Read({}, x)','ARead({})'):
            self.assertEqual(typed_calls(s,["Read"]),[])
