"""Synthetic controls. No archive, model or official labels."""
import unittest

from blind_event_coverage import event_body
from blind_event_evidence import orders
from blind_node_review import dump, INSTRUCTION
from blind_receipt_specificity import ReceiptAudit
from blind_three_arm import (case_mean, difference, manifest, parse, prompts, schedule,
                             score, transition)
from blind_three_replay import headroom
from evidence_binding import Source, node_request
from test_blind_event_binding import before, raw, YES, NO


def row(index=0, other=False):
    b = dict(before(), question=str(index), candidates=[
        dict(id=i, fault_object="x", root_cause=i) for i in ("a", "b")])
    text = raw([YES, NO])
    body, uid = event_body(b, "n.1", text, "toward_disabled")
    event = body["observations"][-1]
    name = "n.2" if other else "n.1"
    source = Source.capture(b, ["scope"], event["tool"], event["arguments"], event["step"], text)
    expected = node_request(b, ["scope"], event["tool"], dict(event["arguments"], name=name))
    audit = ReceiptAudit(b, lambda x: ({("a", "b")}, "same"))
    return dict(uid=uid, case=(index,), kind="target", prefix=uid, body=body, focus=name, audit=audit,
                lead=b["candidates"][0], expected=expected, source=source)


class Trial(unittest.TestCase):
    def test_prompt_changes(self):
        r = row()
        versions = prompts(r["body"], r["focus"])
        self.assertTrue(versions["A"].startswith(INSTRUCTION))
        self.assertEqual(versions["B"], versions["A"].replace("one to three", "one to seven"))
        self.assertNotIn("check_target", versions["A"])
        self.assertNotIn("lead", versions["C"])

    def test_rotations(self):
        rows = [row(i) for i in range(63)]
        slots = schedule(rows)
        self.assertEqual(manifest(slots), manifest(schedule(rows[::-1])))
        self.assertEqual(manifest(slots)["all"]["positions"], {k: [21]*3 for k in "ABC"})
        with self.assertRaises(ValueError):
            schedule(rows + rows[:1])

    def test_no_duplicate_or_foreign_refs(self):
        r = row()
        ids = [s["id"] for obs in r["body"]["observations"] for s in obs["spans"]]
        text = dump(dict(choice="a", evidence_ids=ids))
        self.assertFalse(parse(r, "A", text)["compliant"])
        self.assertTrue(parse(r, "B", text)["compliant"])
        for refs in [ids[:1]*2, ["?"], [{}], None]:
            result = parse(r, "B", dump(dict(choice="a", evidence_ids=refs)))
            self.assertFalse(result["compliant"])
            self.assertEqual(result["status"], "selected")

    def test_invalid(self):
        r = row()
        for x in ['{"choice":"a","choice":"b","evidence_ids":[]}', "[]", "oops", "{}"]:
            self.assertEqual(parse(r, "A", x)["status"], "format")
        self.assertEqual(parse(r, "A", None)["status"], "missing")
        self.assertEqual(parse(r, "A", dump(dict(choice="z", evidence_ids=[])))["status"], "invalid_choice")

    def test_target_mismatch_and_unknown(self):
        for other in (True, False):
            r = row(other=other)
            claim = orders(r["body"]["observations"][-1])[-1]
            reply = dict(choice=None, joint=None, event=claim, target_direction=claim["state"])
            result = parse(r, "C", dump(reply))
            self.assertEqual(result["local"], "supports")
            self.assertEqual(result["direction"], "cross_object" if other else "verified")
            self.assertTrue(parse(r, "C", dump(dict(reply, target_direction=None)))["compliant"])

    def test_clustered_bounds(self):
        a, b = row(1), row(2)
        s = dict(a, prefix="different")
        self.assertEqual(case_mean([(a,1),(a,0),(s,1),(b,0)]), 0.375)
        result = difference([(a, 1, None), (b, None, 1)])
        self.assertEqual((result["lower"], result["primary"], result["upper"]), (-0.5, 0, 0.5))
        self.assertIsNone(result["matched"])

    def test_harm(self):
        self.assertEqual(transition(True, "abstain", 0), "right_abstain")
        self.assertEqual(transition(True, "missing", None), "unscorable")
        self.assertEqual(transition(True, "selected", 0), "right_lost")
        self.assertEqual(transition(False, "selected", 1), "corrected")
        self.assertEqual(transition(None, "selected", 1), "unlinked")

    def test_receipt_binding(self):
        slots = schedule([row()])
        _, _, key, pid = slots[0]
        rec = dict(prompt_sha256=key, payload_sha256=pid, text=dump(dict(choice="b", evidence_ids=[])))
        judge = lambda case, p: p["id"] == "a"
        for bad in ([rec, rec], [dict(rec, payload_sha256="wrong")], [dict(rec, prompt_sha256="wrong")]):
            with self.assertRaises(ValueError):
                score(slots, bad, judge)
        out = score(slots, [rec], judge)["counts"]
        self.assertEqual(out["target_A"]["right_lost"], 1)
        self.assertEqual(out["target_C"]["missing"], 1)

    def test_candidate_ceiling(self):
        rows = [row(i) for i in range(3)]
        stats = headroom(rows, lambda c,p: p["id"] == "abc"[c[0]])["all"]
        self.assertEqual([stats[k] for k in ("right","correctable","unreachable")], [1,1,1])
