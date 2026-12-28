"""Synthetic checks with no archive, label or provider."""
from types import SimpleNamespace as NS
import unittest

from asrs_decision import Candidate, Finding
from asrs_scheduling import CORDON, SELECTOR
from candidate_context82 import advance, project, render


def receipt(i, tool="Read", **args):
    return dict(step=i, tool=tool, status="observed", error=None, args=args)


def pair(cause, app="checkout", scope="one"):
    key = cause + "@app/" + app
    c = Candidate(key, "snapshot", Finding(frozenset([1,2])),
                  Finding(frozenset([1,2,3])), Finding(), Finding())
    conditions = {k:dict(verdict=v.value, positive=[1,2] if k=="B" else [1,2,3] if k=="M" else [])
                  for k,v in c.conditions.items()}
    info = dict(candidate_source="observed", candidate=key, conditions=conditions,
                competition_scope_key=["placement", scope, app], validator="snapshot_scheduling",
                displayed_removal_witnesses={CORDON:["edge"]},
                captured_placement_predicates=dict(nodes=["edge","other"], refs=[1,2,3],
                                                  blocked={CORDON:["edge"]}))
    return c, info


def ledger(app="checkout"):
    return NS(namespace="space", state={}, entries=[receipt(i) for i in (1,2,3)],
              evaluated=[pair(CORDON,app),pair(SELECTOR,app)])


def history(old="3m", new="20s", state="true", name="edge"):
    return (f"Name: {name}\nUnschedulable: {state}\nEvents:\n"
            f" Normal NodeSchedulable {old} kubelet Node {name} status is now: NodeSchedulable\n"
            f" Normal NodeNotSchedulable {new} kubelet Node {name} status is now: NodeNotSchedulable")


def pending_fixture():
    l = ledger()
    pod = dict(name="pod-a", owner="ReplicaSet/rev-a",status="Pending",scheduler_events=[dict(
        nodes=2,restrictions=["1 node(s) were unschedulable",
                              "1 node(s) didn't match Pod's node affinity/selector"])])
    l.facts = lambda kind: [(1,pod)] if kind=="pod" else [(3,dict(count=2))]
    offer = dict(goals=["owner_binding"],refs=[1,3],check=dict(basis=1, tool="DescribeResource",
                 arguments=dict(resource_type="replicaset",namespace="space",name="rev-a")))
    return l, pod, offer


class ProjectionTest(unittest.TestCase):
    def test_event_does_not_name_target_or_resolve_disjunction(self):
        l,pod,offer = pending_fixture()
        p = project(l,offer)
        self.assertNotIn("checkout", render(p))
        self.assertNotIn("candidates",p)
        self.assertIn("node_affinity_or_selector",p["scheduler_reasons"])
        self.assertNotIn(SELECTOR,p["scheduler_reasons"])
        pod["scheduler_events"][0]["restrictions"].append("unknown")
        self.assertIsNone(project(l,offer))

    def test_cross_owner_or_namespace(self):
        for k,v in (("name","rev-b"), ("namespace","other"), ("resource_type","node")):
            l,_,offer = pending_fixture()
            offer["check"]["arguments"][k]=v
            self.assertIsNone(project(l,offer))

    def test_no_hypothesis_only_or_single_member(self):
        l = ledger()
        l.evaluated[0][1]["candidate_source"]="draft"
        self.assertIsNone(project(l))
        l = ledger()
        l.evaluated[1] = pair(SELECTOR, scope="two")
        self.assertIsNone(project(l))

    def test_provenance(self):
        for change in (dict(error="tool failed"),dict(status="unavailable"),
                       dict(tool="CheckServiceConnectivity"),dict(step=-1)):
            l = ledger()
            l.entries[0].update(change)
            self.assertIsNone(project(l))
        for change in (dict(positive=[77]),dict(negative=[2]),dict(source_conflicts=[2]),
                       dict(positive=[]),dict(verdict="unknown")):
            l = ledger()
            l.evaluated[0][1]["conditions"]["M"].update(change)
            self.assertIsNone(project(l))

    def test_multiple_groups_and_conflicts(self):
        l=ledger()
        l.evaluated.extend(ledger("alt").evaluated)
        self.assertIsNone(project(l))
        l=ledger()
        l.state["conflicting_pods"]=[1]
        self.assertIsNone(project(l))

    def test_renaming_and_order(self):
        l=ledger()
        p=project(l)
        l.evaluated.reverse()
        self.assertEqual(p,project(l))
        self.assertEqual(render(p).replace("checkout","api"),render(project(ledger("api"))))
        self.assertEqual(len(p["candidates"]),2)

    def test_direction_and_timing(self):
        l=ledger()
        l.entries.append(receipt(4,"DescribeResource",resource_type="node",name="edge"))
        for row, expected in [(history(),"toward_disabled"), (history("20s","3m","false"),"toward_enabled"),
                              (history("20s","20s"),"order_unknown"),
                              (history(state="false"),"state_conflict")]:
            l.raw=lambda i:row
            packet=project(l)
            self.assertEqual(packet["history"]["direction"],expected)
            self.assertEqual({c["target"] for c in packet["candidates"]},{"app/checkout"})
        l.raw=lambda i:history(name="other")
        self.assertNotIn("history",project(l))
        l.raw=lambda i:history()
        l.entries[-1]["args"]["name"]="other"
        self.assertNotIn("history",project(l))

    def test_single_carry_and_no_failed_action(self):
        l=ledger()
        rows=[]
        tool = NS(step_id=3,action_type="tool",error=None)
        block=advance(l,[tool],{},rows)
        self.assertTrue(block)
        choice=NS(step_id=4,action_type="internal",action_name="SelectSymptom",error=None,prompt=block)
        self.assertEqual(advance(l,[choice],{},rows),block)
        choice.step_id=5
        self.assertEqual(advance(l,[choice],{},rows),"")
        tool.error="failed"
        self.assertEqual(advance(l,[tool],{},[]),"")
        choice.step_id=4
        choice.prompt="unrelated"
        self.assertEqual(advance(l,[choice],{},rows[:1]),"")

    def test_no_display_after_unrelated_read(self):
        l=ledger()
        l.entries.append(receipt(4, "Other"))
        self.assertEqual(advance(l,[NS(step_id=4,action_type="tool",error=None)],{},[]),"")

    def test_reverse_is_an_involution_and_preserves_provenance(self):
        from candidate_replay82 import reverse_order
        packet = project(ledger())
        other = reverse_order(packet)
        self.assertEqual(other["candidates"], packet["candidates"][::-1])
        self.assertNotEqual(other, packet)
        self.assertEqual(reverse_order(other), packet)
        self.assertEqual(other["refs"], packet["refs"])
        self.assertIsNone(reverse_order(None))

    def test_earlier_native_submission_beats_later_review(self):
        from candidate_replay82 import first_submit
        from unittest.mock import patch
        from pathlib import Path
        steps = [dict(raw_model_output=t) for t in ("bad", "first", "later")]
        calls = [dict(text=s["raw_model_output"], response_id=str(i)) for i,s in enumerate(steps)]
        parser = NS(parse=lambda t:dict(type="tool",action_name="Submit",
                                      action_input=dict(top_3_predictions=[t])),
                    validate_submit_payload=lambda args:args["top_3_predictions"]==["bad"])
        with patch("candidate_replay82.read",return_value=dict(steps=steps)), \
                patch("candidate_replay82.journal",return_value=calls):
            rec, rid = first_submit((Path("trace.json"), ("class","id"), 3, ["later"], "aligned", ""),parser)
        self.assertEqual((rec[2],rec[3],rid),(2,["first"],"1"))
