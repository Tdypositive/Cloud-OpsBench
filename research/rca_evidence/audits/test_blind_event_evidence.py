"""Synthetic claims for the offline protocol. No archive or model required."""
import json
import unittest

from blind_event_evidence import Evidence, INSTRUCTION, packet, receipt
from blind_node_review import dump
from test_blind_event_attribution import YES, NO, event, row


def body(lines=(YES, NO), node="n.1"):
    history = event(list(lines), node)
    history["arguments"]["resource_type"] = "nodes"
    rows = [dict(step=i, tool="read", status="observed", arguments=dict(name=f"x{i}"),
                 spans=[dict(id=f"E{i}.0", text="record")]) for i in range(4)]
    return dict(question="why", observations=rows+[history],
                candidates=[dict(id=k, fault_object="resource", root_cause=k) for k in "abc"])


def project(view):
    # Controlled fixture only. A different subset supports a different group.
    steps = {r["step"] for r in view["observations"]}
    if {0, 1, 2} <= steps:
        return dict(joint_covers=[["b", "a"]])
    if steps == {0, 1, 3}:
        return dict(joint_covers=[["a", "c"]])


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.b = body()
        self.p = Evidence(self.b, project)
        self.refs = [receipt(r) for r in self.b["observations"][:-1]]
        self.j = dict(members=["b", "a"], sources=self.refs[:3])
        self.e = dict(node="n.1", state="toward_disabled",
                      lines=[s["id"] for s in self.b["observations"][-1]["spans"][1:]])
        self.a = dict(choice="c", joint=self.j, event=self.e)

    def score(self, **overrides):
        return self.p.score(dump(dict(self.a, **overrides)))

    def test_split(self):
        self.assertEqual(self.score(choice=None), dict(choice="abstain", joint="supported",
            event="ordered", trigger="unknown", symptom_link="unknown"))
        self.assertEqual(self.score(choice="other")["choice"], "invalid")
        self.assertEqual(self.score(joint=None, event=None)["choice"], "listed")
        self.assertEqual(self.score(joint=None)["joint"], "unknown")
        self.assertEqual(self.score(event=None)["event"], "unknown")

    def test_no_repair(self):
        for text in ["{}", "null", "no", '{"choice":null,"choice":null,"joint":null,"event":null}',
                     dump(dict(self.a, trigger=True))]:
            self.assertIsNone(self.p.score(text))
        for j in [[], {}, dict(self.j, sources=[{}]), dict(self.j, members=["a", "a"]),
                  dict(self.j, members=["a", "c"]), dict(self.j, sources=self.refs),
                  dict(self.j, sources=self.refs[:2]), dict(self.j, sources=self.refs[1:]),
                  dict(self.j, sources=self.refs[:2]+self.refs[:1]),
                  dict(members=["c", "a"], sources=self.refs[:2]+self.refs[3:])]:
            self.assertEqual(self.score(joint=j)["joint"], "unsupported")
            self.assertEqual(self.score(joint=j)["event"], "ordered")

    def test_no_single_or_header_proves_order(self):
        ids = self.e["lines"]
        for lines in [[], ids[:1], ids[::-1], ids[:1]*2, ["E-1.37", ids[1]], ["E0.0", ids[1]]]:
            self.assertEqual(self.score(event=dict(self.e, lines=lines))["event"], "unsupported")
        one = dict(self.e, state="disabled", lines=ids[1:])
        self.assertEqual(self.score(event=one)["event"], "single")
        self.assertEqual(self.score(event=dict(one, node="nX1"))["event"], "unsupported")

    def test_direction_from_age_not_order(self):
        for lines, label in [([NO, YES], "toward_disabled"),
                             ([row("NodeNotSchedulable", "60m"), YES], "toward_enabled")]:
            for seq in [lines, lines[::-1]]:
                ev = Evidence(body(seq), project).events
                self.assertEqual([e["state"] for e in ev if len(e["lines"]) == 2], [label])

    def test_no_invented_pair(self):
        for lines in [[], [YES], [YES, NO.replace("4m", "21m")], [YES, YES, NO],
                      [YES, NO.replace("n.1", "nX1")], [YES, NO.replace("4m", "?")]]:
            self.assertFalse(any(len(e["lines"]) == 2 for e in Evidence(body(lines), project).events))

    def test_bound_receipts(self):
        for field, value in [("tool", "other"), ("arguments", {"name": "other"}),
                             ("spans", [dict(id="E0.0", text="changed")])]:
            other = body()
            other["observations"][0][field] = value
            self.assertEqual(Evidence(other, project).score(dump(self.a))["joint"], "unsupported")

    def test_reject_malformed_inputs(self):
        for i in (0, -1):
            b = body()
            b["observations"][i]["spans"][0]["id"] = "E1.0"
            with self.assertRaises(ValueError):
                packet(b)
        self.b["observations"][-1]["arguments"]["resource_type"] = "pods"
        with self.assertRaises(ValueError):
            packet(self.b)

    def test_rename_and_permute(self):
        name = "new-42"
        b = body([s.replace("n.1", name) for s in [YES, NO]], name)
        b["candidates"].reverse()
        b["observations"][:4] = b["observations"][:4][::-1]
        proof = Evidence(b, project)
        self.assertEqual(proof.joint, self.p.joint)
        self.assertEqual(proof.events[-1]["node"], name)
        self.assertEqual(proof.events[-1]["state"], "toward_disabled")

    def test_no_derived_fields(self):
        original = json.loads(self.p.prompt[len(INSTRUCTION):])
        for r in original["observations"][:-1]:
            ref = r.pop("receipt")
            self.assertEqual(receipt(r), ref)
        self.assertEqual(original, self.b)


if __name__ == "__main__":
    unittest.main()
