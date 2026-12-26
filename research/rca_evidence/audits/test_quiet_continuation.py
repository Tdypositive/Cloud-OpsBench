import unittest
from unittest.mock import patch
from branch_ledger import Denied
from quiet_continuation import event, follow, schedule, sha


class Follow(unittest.TestCase):
    def setUp(self):
        self.panel=[dict(case=("type",str(i)),n=4,steps=[] if i<5 else ["SelectSymptom"],
                         plain=str(i),msg="/notice",trace={}) for i in range(13)]
        self.source=[dict(prompt_sha256=sha(str(i)+m)) for i in range(13) for m in ("","/notice")]

    @staticmethod
    def transition(row,trace,reply,notice):
        p=row["plain"]
        if p=="0" and not notice:
            return None,dict(action="submit")
        status="invalid" if p=="4" and notice else "symptom"
        return p+("B" if notice else "A"),dict(action=status)

    def test_boundaries(self):
        with patch("quiet_continuation.replay",side_effect=self.transition):
            rows,bank,payloads=follow(self.panel,self.source[::-1])
        self.assertEqual(len(payloads),13)
        self.assertNotIn("a",rows[0]["prompts"])
        self.assertEqual(rows[4]["prompts"],{"a":"4A","b":"4B"})
        for r in rows[:4]:
            self.assertEqual(r["prompts"]["keep"],r["prompts"]["b"]+"/notice")
        self.assertEqual([p for _,p in bank][:5],["0B","0B/notice","1B/notice","1B","1A"])
        self.assertEqual([p["messages"][0]["content"] for p in payloads],[p for _,p in bank])

    def test_missing(self):
        with self.assertRaises(Denied):
            follow(self.panel,self.source[:-1])

    def test_duplicate_is_shared(self):
        bank,payloads=schedule([dict(prompts=dict(a="same",b="same",keep="same+"))])
        self.assertEqual([p for _,p in bank],["same","same+"])
        self.assertEqual(len(payloads),2)

    def test_exact_event(self):
        self.assertTrue(event("event: NodeNotSchedulable"))
        self.assertFalse(event("NodeSchedulable NoNodeNotSchedulable"))

    def test_carried_terminal_and_no_imputed_recovery(self):
        from quiet_continuation_score import summarize
        from test_quiet_decision_score import draft,reply,judge,OutputParser,MARKER
        row=dict(case=("x","1"),msg=MARKER+'{"node_observed":"n0"}',
                 history=dict(root_cause="node_selector_mismatch",fault_object="app/x"),
                 steps=["a","b","c"],prior_differences=[],tools=(),symptoms=("valid",))
        prev=reply('Action: SelectSymptom\nAction Input: {"symptom_id":"valid"}')
        item=dict(pair=2,row=row,info={},source=dict(a=reply(draft(False)),b=prev),
                  prompts=dict(b="decision",keep="decision"+row["msg"]))
        bank,_=schedule([item])
        new=[dict(reply(draft(True)),prompt_sha256=bank[0][0])]
        result=summarize([item],bank,new,OutputParser(),judge)
        end=result["details"][0]["horizon5"]
        self.assertTrue(end["a"]["carried"])
        self.assertEqual(result["totals"]["a_to_b"],{"wrong_right":1})
        self.assertEqual(result["totals"]["b_to_keep"],{"right_missing":1})
        self.assertEqual(result["usage"]["tokens"],19)
        new.append(dict(reply("bad"),prompt_sha256=bank[1][0]))
        self.assertEqual(summarize([item],bank,new,OutputParser(),judge)["totals"]["b_to_keep"],
                         {"right_invalid":1})
        with self.assertRaises(Denied):
            summarize([item],bank,new[::-1],OutputParser(),judge)
