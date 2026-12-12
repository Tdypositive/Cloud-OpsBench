"""Lossless shared terminal review packet regression."""
from copy import deepcopy
import unittest
import joint_terminal_shared as shared
import joint_terminal_review as original
from performance_semantic_review import digest
import test_joint_terminal_review as fixtures


class SharedJointReviewTest(unittest.TestCase):
    def setUp(self):
        f=fixtures.JointTerminalReviewTest()
        f.setUp()
        self.incident=f.incident
        self.context=deepcopy(f.context)
        source=next(s for s in self.incident["source_context"]["sources"] if s["lines"])
        row=next(r for r in self.incident["observations"] if r["observation"])
        # Real fixture text may be short. Test reference helper separately
        # with a long exact source and receipt; the real packet stays immutable.
        self.context["observations"].append({"step":source["ref"],"status":"observed",
            "spans":[{"id":"E101.0","text":"\n".join(x[1] for x in source["lines"])}]})
        self.context["observations"].append({"step":row["ref"],"status":"observed",
            "spans":[{"id":"E102.0","text":row["observation"]}]})
        self.v1=original.prepare(self.incident,self.context)
        self.packet=shared.prepare(self.incident,self.context)
        self.response=dict(f.response,packet_id=self.packet["packet_id"])

    def test_canonical_round_trip_and_same_verdicts(self):
        self.assertEqual(shared.decode(self.packet),self.v1)
        a=original.validate(self.v1,dict(self.response,packet_id=self.v1["packet_id"]))
        b=shared.validate(self.packet,self.response)
        self.assertTrue(b["both_checks_positive"])
        self.assertEqual(a["incident"],b["incident"])
        self.assertEqual(a["final"],b["final"])
        self.assertFalse(b["native_acceptance_authorized"])
        self.assertIn("same_source_lines",shared.prompt(self.packet))

    def test_reference_requires_exact_same_receipt_and_unambiguous_lines(self):
        txt="source statement "*10
        rows={10:[txt,"other"],11:[txt,txt]}
        obs={12:txt}
        span={"id":"E1","text":txt}
        self.assertEqual(shared.reference(span,10,rows,obs),
            {"id":"E1","same_source_lines":{"ref":10,"start":1,"end":1}})
        self.assertEqual(shared.reference(span,12,rows,obs),{"id":"E1","same_incident_receipt":12})
        for ref in (11,13,True,"10"):
            self.assertIsNone(shared.reference(span,ref,rows,obs))
        self.assertIsNone(shared.reference(dict(span,text=txt.strip()),10,rows,obs))

    def test_tamper_packet_or_reference_not_repaired(self):
        for key,val in (("original_packet_id","other"),("shared_span_count",99)):
            changed=deepcopy(self.packet)
            changed[key]=val
            changed["packet_id"]=digest({k:v for k,v in changed.items() if k!="packet_id"})
            self.assertIsNone(shared.decode(changed))
        changed=deepcopy(self.packet)
        changed["final_context"]["observations"][0]["spans"][0]={"id":"E1.0","same_incident_receipt":99999}
        changed["packet_id"]=digest({k:v for k,v in changed.items() if k!="packet_id"})
        self.assertIsNone(shared.decode(changed))
        self.assertIsNone(shared.validate(self.packet,dict(self.response,packet_id=self.v1["packet_id"])))

    def test_negative_result_remains_negative(self):
        r=deepcopy(self.response)
        r["final"]["verdict"]="conflict"
        self.assertFalse(shared.validate(self.packet,r)["both_checks_positive"])
        r["final"]["evidence_ids"]=["invented"]
        self.assertIsNone(shared.validate(self.packet,r))
