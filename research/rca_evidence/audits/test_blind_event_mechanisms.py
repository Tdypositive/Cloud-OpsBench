"""Synthetic audit fixtures. No credentials, model, labels or archived data."""
import unittest

from blind_event_mechanisms import aggregate, annotate, diagnose, pre_read, INSTRUCTION, dump
from blind_event_preview import views
from test_blind_event_attribution import YES, NO, A, B, event


def fixture():
    before = [dict(tool="tool"+str(i),step=i,spans=[dict(id=f"E{i}.0",text="value")])
              for i in (1,2)]
    full = dict(observations=before+[event([YES,NO])], candidates=[dict(A,id="x"),dict(B,id="y")])
    prompts = [INSTRUCTION+dump(b) for b in views(full,"toward_disabled")]
    return dict(status="toward_disabled",prompts=prompts)


def project(body):
    assert all(row["step"]>0 for row in body["observations"])
    if len(body["observations"])==2:
        return dict(joint_covers=[["y","x"]])


class Mechanisms(unittest.TestCase):
    def test_loss_ties(self):
        self.assertEqual(diagnose([[1,0],[0,0]]),("initial_loss","loss_to_both_wrong"))
        self.assertEqual(diagnose([[1,0],[1,1]]),("initial_loss","loss_to_both_right"))

    def test_rebuild_and_omission(self):
        x = pre_read(fixture(),B,project)
        self.assertEqual(x["lost"],["tool1","tool2"])
        self.assertEqual(x["facts"]["same_object_rival"],1)
        self.assertFalse(annotate(x,0,x["ids"]["x"],["E1.0"])["recovered"])
        self.assertTrue(annotate(x,1,x["ids"]["y"],["E2.0","E1.0"])["recovered"])

    def test_masked_span_invalid(self):
        x = pre_read(fixture(),B,project)
        with self.assertRaises(ValueError):
            annotate(x,0,x["ids"]["y"],[x["roles"][0]])

    def test_no_cover(self):
        x = pre_read(fixture(),None,lambda b:None)
        self.assertEqual((x["facts"]["target_available"], x["facts"]["joint"]),(0,0))
        self.assertEqual(x["lost"],[])

    def test_evidence_drift(self):
        r = fixture()
        r["prompts"][0] = r["prompts"][0].replace("value","changed")
        with self.assertRaises(ValueError):
            pre_read(r,B,project)

    def test_shared_refs_and_case_count(self):
        v = pre_read(fixture(),B,project)
        pair = [annotate(v,i,v["ids"][key],["E1.0"]) for i,key in enumerate(("x","y"))]
        r = aggregate([("case",v,[pair,pair])]*2, lambda case,c:c["id"]=="y")
        c = r["groups"]["repeated_gain"]
        self.assertEqual((c["same_refs_changed_pick"],c["cases"],c["prefixes"]),(4,1,2))


if __name__ == "__main__":
    unittest.main()
