import unittest
from blind_node_review import before_read, event_observation, finish, parse, dump, requests


class Views(unittest.TestCase):
    def setUp(self):
        self.draft = [dict(root_cause="x",fault_object="a",rank=1),
                      dict(root_cause="y",fault_object="a",rank=2)]
        self.target = dict(root_cause="x",fault_object="b")
        self.obs = [dict(step=2,spans=[dict(id="E2.0",text="event")])]
        self.pair = before_read("question",self.obs,self.draft,self.target)
        self.raw = dict(step=-2,status="observed",tool="DescribeResource",arguments=dict(name="n"),
            spans=[dict(id="E-2.0",text="Name: n\nState: good\nEvents: <none>")])
        self.event = event_observation(self.raw,"n")
        self.a,self.b,self.c = finish(self.pair,self.event)

    def test_rank_and_order(self):
        flipped = [dict(x,rank=7) for x in self.draft[::-1]]
        self.assertEqual(self.pair,before_read("question",self.obs,flipped,self.target))
        self.assertNotIn('"rank"',self.b)
        self.assertNotIn('"lead"',self.c)

    def test_noop(self):
        a,b=before_read("question",self.obs,self.draft,self.draft[0])
        self.assertEqual(a,b)
        self.assertEqual(len(requests([dict(prompts=finish((a,b),self.event))])),2)

    def test_no_post_read_leak(self):
        alt = dict(self.event,spans=[dict(id="E-2.20",text="Events: change")])
        a,b,c = finish(self.pair,alt)
        self.assertEqual((a,b),(self.a,self.b))
        self.assertNotEqual(c,self.c)
        self.assertNotIn("State: good",self.c)

    def test_source(self):
        with self.assertRaises(ValueError):
            event_observation(self.raw,"another")
        self.raw["spans"][0]["id"]="E-2.1"
        with self.assertRaises(ValueError):
            event_observation(self.raw,"n")

    def test_wrong_arm(self):
        a,b = self.pair
        pick = next(x["id"] for x in b["candidates"] if x not in a["candidates"])
        text = dump(dict(choice=pick,evidence_ids=["E2.0"]))
        self.assertEqual(parse(self.a,text)[0],"invalid")
        self.assertEqual(parse(self.b,text)[0],"selected")
        text = dump(dict(choice=pick,evidence_ids=[self.event["spans"][0]["id"]]))
        self.assertEqual(parse(self.b,text)[0],"invalid")
        self.assertEqual(parse(self.c,text)[0],"selected")

    def test_abstention(self):
        self.assertEqual(parse(self.a,'{"choice":null,"evidence_ids":[]}')[0],"abstain")
        for text in ('{"choice":null,"choice":null,"evidence_ids":[]}',"{}",'{"choice":null,"evidence_ids":["E2.0"]}'):
            self.assertEqual(parse(self.b,text)[0],"invalid")
