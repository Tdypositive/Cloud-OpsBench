"""Evidence lineage and yield boundaries for standalone event delivery."""
import unittest
from types import SimpleNamespace as NS

from cdea_event_delivery import TRIGGER, joint_witness, event_view, render, split_observations, verify


class Events(unittest.TestCase):
    def setUp(self):
        self.entry = dict(step=-3, status="observed", tool="DescribeResource",
                          args=dict(name="node-a", resource_type="nodes"))
        self.raw = "Name: node-a\nOther: hidden\nEvents:\r\n  α\n  z"
        self.record = dict(trigger=TRIGGER, source_step=2, read=dict(receipt=self.entry))

    def test_exact_offsets_and_empty(self):
        row = event_view(self.entry,self.raw)
        for s in row["spans"]:
            offset=int(s["id"].split(".")[1])
            self.assertEqual(self.raw[offset:offset+len(s["text"])],s["text"])
        self.assertNotIn("hidden",render([row]))
        empty = event_view(self.entry,"Name: node-a\nEvents: <none>")
        self.assertEqual(empty["spans"][0]["text"],"Events: <none>")

    def test_unbound_or_conflicting(self):
        for raw in (None,"Name: node-a",self.raw.replace("node-a","other"),self.raw+"\nEvents: x"):
            self.assertIsNone(event_view(self.entry,raw))
        self.assertIsNone(event_view(dict(self.entry,error="failed"),self.raw))

    def test_only_planned_excerpts(self):
        ledger = NS(entries=[self.entry],raw=lambda ref:self.raw)
        rows = [dict(ref=-3,observation=self.raw)]
        self.assertEqual(split_observations(ledger,[],rows),(rows,[]))
        full,views=split_observations(ledger,[self.record],rows)
        self.assertEqual(full,[])
        self.assertEqual(views,[event_view(self.entry,self.raw)])

    def test_delivery(self):
        rows = [dict(step=2), self.entry]
        steps = [dict(prompt=""),dict(prompt=""),dict(prompt=render([event_view(self.entry,self.raw)]))]
        def check():
            verify(dict(steps=steps),rows,[dict(step=-3,observation=self.raw)],[self.record],True)
        check()
        steps[-1]["prompt"]=""
        with self.assertRaises(ValueError):
            check()

    def test_joint_witness_requires_same_scope_and_current_receipt(self):
        plan=dict(refs=[1,2],scope=["scope"])
        view=dict(candidate_scope=["scope"],joint_cover_without_singleton=True,
                  displayed_relations=dict(initiating_change="unknown",joint_covers=[["x","y"]],basis_refs=[2]))
        decision=dict(mode="yield",tier="verified",reason="current_native_local_key_progress",
                      step=2,witnesses=[dict(ref=2,condition="M",verdict="supported",candidate=k) for k in "xy"])
        self.assertTrue(joint_witness(decision,2,plan,[view]))
        for alt in (dict(view,candidate_scope=["foreign"]),dict(view,joint_cover_without_singleton=False)):
            self.assertFalse(joint_witness(decision,2,plan,[alt]))
        self.assertFalse(joint_witness(decision,1,plan,[view]))
        decision["witnesses"][1]["ref"]=1
        self.assertFalse(joint_witness(decision,2,plan,[view]))

    def test_experiment_flag_cannot_enable_asrs(self):
        from native_main_experiment import make_plan
        with self.assertRaisesRegex(ValueError,"without ASRS"):
            make_plan(None,[],cohort_digest="",model="m",temperature=0,qwen=False,settings={},seed=0,
                      stateful_cdea=True,node_event_lines=True,selected_arms=["native_cdea","native_cdea_asrs"])
