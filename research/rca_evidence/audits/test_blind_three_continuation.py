"""Exercise phase 68 boundary, component transitions, archive checks and missingness."""
import io
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from blind_node_review import dump
from blind_three_arm import schedule
from blind_three_components import combine, transitions
from blind_three_continuation import check_history, archive, SELECT, NEW, RUN68, digest
from branch_ledger import Denied
from test_blind_three_main import mock_panel
from test_blind_three_arm import row


def reply(slot, pick="a"):
    _, arm, key, pid = slot
    record = (dict(choice=pick, evidence_ids=[]) if arm in "AB" else
              dict(choice=pick, joint=None, event=None, target_direction=None))
    return dict(prompt_sha256=key, payload_sha256=pid, text=dump(record))


def grades(c, p):
    return dict(CA=int(p["id"] != "c"), FA=int(p["id"] != "a"), JRA=int(p["id"] == "b"))


class Continuation(unittest.TestCase):
    def test_all_lengths(self):
        slots = mock_panel()
        old = list(map(reply, slots[:12]))
        new = list(map(reply, slots[13:]))
        for n in range(54):
            report = combine(slots, old, new[:n], grades)
            self.assertEqual(report["complete_inputs"], 4 + max(n-2, 0)//3)
            self.assertEqual(sum(v["received"] for v in report["phase68"].values()), n)
        self.assertEqual(report["complete_inputs"], 21)
        self.assertEqual(report["combined"]["C"]["received"], 21)

    def test_no_timeout_fill_no_reorder(self):
        slots = mock_panel()
        old = list(map(reply, slots[:12]))
        new = list(map(reply, slots[13:]))
        for bad in ([reply(slots[12])], new[::-1], new[:1]*2, old[:1]):
            with self.assertRaises(Denied):
                combine(slots, old, bad, grades)

    def test_loss_and_gain(self):
        r = row()
        r["body"]["candidates"].append(dict(id="c", fault_object="other", root_cause="b"))
        slots = schedule([r])
        stream = [reply(s, dict(A=None, B="b", C="c")[s[1]]) for s in slots]
        report = transitions(slots, stream, grades)
        self.assertEqual(report["C"]["both"], 1)
        self.assertEqual(report["B"]["JRA"], 1)
        self.assertEqual(report["ordered_BC"]["C_lost"], 1)
        self.assertEqual(report["A"]["abstain"], 1)
        self.assertEqual(report["A"]["object_lost"], 0)
        stream[-1]["text"] = None
        self.assertEqual(transitions(slots, stream, grades)["ordered_BC"]["both_selected"], 0)

    def test_history_bound(self):
        old = [dict(plan="prior")]
        tail = [dict(plan=NEW, run=RUN68)]
        with patch("blind_three_continuation.SNAPSHOT", digest(old)):
            check_history(old+tail)
            for stream in (old, tail+old, old+tail+old, old+[dict(plan=NEW, run="0")]):
                with self.assertRaises(Denied):
                    check_history(stream)

    def test_retained_receipt_binding(self):
        with TemporaryDirectory() as d:
            p = Path(d)/"mock.tar.gz"
            event = dict(kind="settle", index=0)
            record = dict(branch=SELECT, reservation_commit="f"*40, opening="old", confirmed=event)
            with tarfile.open(p, "w:gz") as f:
                for name, body in (("replies.jsonl", {}), ("receipts/test-0.json", record)):
                    meta = tarfile.TarInfo("v2-run/"+name)
                    data = dump(body).encode()
                    meta.size = len(data)
                    f.addfile(meta, io.BytesIO(data))
            self.assertEqual(archive(p, "test", "old", [event]), [{}])
            for opening, events in (("other", [event]), ("old", [{}]), ("old", [])):
                with self.assertRaises(Denied):
                    archive(p, "test", opening, events)

    def test_intervals_exclude_open_holds(self):
        from blind_three_timing import elapsed
        slots = mock_panel()
        events = [(dict(kind="claim", approval=dict(slots=[s[3] for s in slots])), 0)]
        for i, (name, t) in enumerate([("reserve", 1), ("settle", 7), ("reserve", 9)]):
            events.append((dict(index=i//2, kind=name, request=slots[i//2][3]), t))
        self.assertEqual(elapsed(slots, events), [("A", 6), ("B", None)])
        events[2] = events[2][0], 0
        with self.assertRaises(Denied):
            elapsed(slots, events)
