"""Synthetic phase 59 paired scoring, no model or benchmark labels."""
import copy
import unittest

from blind_event_score import estimate, score, reconcile, sensitivity
from blind_event_register import documents, MODEL
from blind_node_review import INSTRUCTION, digest, dump
from test_blind_event_attribution import YES, NO, event, A, B
from blind_event_preview import views


def trial():
    panel, bank, replies = [], {}, []
    for i, (lines, status) in enumerate([([YES,NO],"toward_disabled"), ([],"no_pair")]):
        body = dict(question=str(i), candidates=[dict(A,id="a"),dict(B,id="b")],
                    observations=[event(lines)])
        prompts = [INSTRUCTION+dump(v) for v in views(body,status)]
        panel.append(dict(prompts=prompts,status=status,case=["fixture",i]))
        for prompt in prompts:
            bank[digest(prompt)] = prompt
    for i,key in enumerate(bank):
        replies.append(dict(prompt_sha256=key, status="received", response_id=f"fake-{i}",
                            model=MODEL, usage=dict(prompt_tokens=20,completion_tokens=5,total_tokens=25,
                                                    completion_tokens_details=dict(reasoning_tokens=3)),
                            finish_reason="stop", text=dump(dict(choice="b" if i else "a",
                                                                 evidence_ids=["E-1.37"]))))
    return panel,list(bank.items()),replies


def judge(case,candidate):
    return candidate["id"] == "b"


class TestScore(unittest.TestCase):
    def test_case_reversal_order_and_cost(self):
        rows = [("x",1,0,True,10,8),("x",0,1,False,3,1),("y",0,1,True,4,7)]
        s = sensitivity(rows)
        self.assertEqual(s["within_case_reversal"],1)
        self.assertEqual((s["first_right"],s["second_right"]),(2,1))
        self.assertEqual((s["reduced_case_accuracy"],s["full_case_accuracy"]),(.25,.75))
        self.assertEqual((s["leave_case_total_min"],s["leave_case_total_max"]),(-4,3))
        self.assertEqual(s["provider_median_delta"],-2)
        self.assertEqual(sensitivity([]),{})

    def test_negative_control_counted_once(self):
        r = score(*trial(),judge)
        self.assertEqual(r["usage"]["received"],3)
        self.assertEqual(r["arms"]["control"]["right"],1)
        self.assertEqual(r["transitions"],{"wrong_to_right":1})
        self.assertEqual(r["paired"]["case_delta"],1)
        self.assertEqual(r["choice_change"],{"mechanism_wrong_to_right":1})

    def test_missing_preserves_known_side(self):
        panel,bank,replies = trial()
        r = score(panel,bank,replies[:1],judge)
        self.assertEqual(r["transitions"],{"incomplete":1})
        self.assertEqual((r["paired"]["worst"],r["paired"]["best"]),(0,1))
        self.assertIsNone(r["paired"]["case_delta"])
        self.assertEqual(r["usage"]["missing"],2)
        self.assertEqual(estimate([(1,None,0)])["best"],0)
        self.assertEqual(estimate([(1,None,1)])["worst"],0)

    def test_case_means_not_trajectory_means(self):
        r = estimate([(1,0,1),(1,0,0),(2,1,0),(3,None,None)])
        self.assertEqual(r["case_delta"],-0.25)
        self.assertEqual(r["worst"],-0.5)
        self.assertAlmostEqual(r["best"],1/6)
        self.assertEqual((r["leave_min"],r["leave_max"]),(-1,0.5))

    def test_abstention_and_malformed(self):
        panel,bank,replies = trial()
        replies[0]["text"] = dump(dict(choice=None,evidence_ids=[]))
        self.assertEqual(score(panel,bank,replies,judge)["transitions"],{"abstain_to_right":1})
        replies[0]["text"] = dump(dict(choice="a",evidence_ids=[event([YES,NO])["spans"][1]["id"]]))
        r = score(panel,bank,replies,judge)
        self.assertEqual(r["arms"]["reduced"]["invalid"],1)
        self.assertEqual(r["paired"]["matched"],0)

    def test_receipt_order_and_duplicates(self):
        panel,bank,replies = trial()
        with self.assertRaises(ValueError):
            score(panel,bank,replies[::-1],judge)
        replies[0]["response_id"] = replies[1]["response_id"]
        with self.assertRaises(ValueError):
            score(panel,bank,replies,judge)

    def test_accounting_requires_bound_reply(self):
        from branch_ledger import digest as fingerprint
        items = [dict(model=MODEL,messages=[dict(role="user",content=str(i))]) for i in range(28)]
        bank = [(digest(str(i)),str(i)) for i in range(28)]
        _,_,a,_ = documents(items,"a"*40,"b"*64)
        reply = trial()[2][0]
        raw = [dict(id=reply["response_id"],usage=reply["usage"],model=MODEL,choices=[])]
        events = [dict(kind="claim",approval=a),dict(kind="reserve",index=0,slot=a["slots"][0],
                  request=a["slots"][0]),dict(kind="settle",index=0,request=a["slots"][0],debit=28,
                  receipt=fingerprint([MODEL,raw[0]["id"]]))]
        doc = dict(events=[dict(e,plan=a["plan"],run="1") for e in events])
        _,counts = reconcile(doc,a,"1",bank,items,raw)
        self.assertEqual(counts["settled_tokens"],28)
        invalid = copy.deepcopy(raw)
        invalid[0]["id"] = "changed"
        with self.assertRaises(ValueError):
            reconcile(doc,a,"1",bank,items,invalid)
        doc["events"].pop()
        self.assertEqual(reconcile(doc,a,"1",bank,items,[])[1]["held_tokens"],a["reserve"])


if __name__ == "__main__":
    unittest.main()
