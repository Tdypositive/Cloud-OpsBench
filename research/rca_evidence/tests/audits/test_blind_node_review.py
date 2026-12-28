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

    def test_bookkeeping(self):
        from blind_review_scoring import summarize, MODEL
        from blind_node_review import digest
        rows = [dict(case=["group","key"],lead=self.draft[0],prompts=[self.a,self.a,self.c])]
        choice = next(x["id"] for x in self.pair[1]["candidates"] if x not in self.pair[0]["candidates"])
        answer = dict(prompt_sha256=digest(self.c),model=MODEL,status="received",finish_reason="stop",
                      text=dump(dict(choice=choice,evidence_ids=[self.event["spans"][0]["id"]])),
                      response_id="r1",usage=dict(prompt_tokens=9,completion_tokens=4,total_tokens=13,
                      completion_tokens_details=dict(reasoning_tokens=2)))
        def judge(case,p):
            return p["fault_object"] == "b"
        report = summarize(rows,[answer],judge)
        self.assertEqual(report["usage"]["planned"],2)
        self.assertEqual(report["usage"]["charged"],15)
        self.assertEqual(report["usage"]["missing"],1)
        self.assertEqual(report["results"]["events"]["cited_history"],1)
        self.assertEqual(report["results"]["expanded_to_events"]["missing_to_right"],1)
        self.assertIsNone(report["results"]["original_to_expanded"]["mean_case_delta"])
        comparison = report["results"]["expanded_to_events"]
        self.assertEqual(comparison["all_slot_case_delta"], 1)
        self.assertEqual(comparison["matched_changed"], 0)
        self.assertIsNone(comparison["matched_case_delta"])
        for altered in (answer,dict(answer,prompt_sha256="unknown"),dict(answer,prompt_sha256=digest(self.a))):
            with self.assertRaises(ValueError):
                summarize(rows,[answer,altered],judge)

    def test_complete_arms(self):
        from blind_review_scoring import summarize, MODEL
        from blind_node_review import digest
        rows = [dict(case=["group","key"],lead=self.draft[0],prompts=[self.a,self.b,self.c])]
        reply = dict(model=MODEL,status="received",finish_reason="stop",
                     usage=dict(prompt_tokens=5,completion_tokens=3,total_tokens=8,
                                completion_tokens_details=dict(reasoning_tokens=0)))
        replies = [dict(reply,prompt_sha256=digest(self.a),response_id="r1",text=dump(dict(choice=None,evidence_ids=[]))),
                   dict(reply,prompt_sha256=digest(self.b),response_id="r2",text="bad"),
                   dict(reply,prompt_sha256=digest(self.c),status="failure")]
        result = summarize(rows,replies,lambda case,p:True)["results"]
        self.assertEqual(result["original"]["right_to_abstain"],1)
        self.assertEqual(result["expanded"]["right_to_invalid"],1)
        self.assertEqual(result["events"]["right_to_failure"],1)

class Billing(unittest.TestCase):
    def trial(self, counts, fail=False, refuse=False):
        from types import SimpleNamespace as NS
        from contextlib import redirect_stdout
        from io import StringIO
        from blind_review_batch import process, budget, digest
        usage = dict(prompt_tokens=counts,completion_tokens=2,total_tokens=counts+2,
                     completion_tokens_details=dict(reasoning_tokens=1))
        self.debits = []
        self.records = []
        self.calls = []
        def commit():
            row = store.doc["batches"][-1]["rows"][-1]
            self.debits.append(row.copy())
            if refuse:
                raise RuntimeError("lost confirmation")
        store = NS(doc={"batches":[], "limit":30_000_000},commit=commit)
        def dispatch(**kw):
            self.calls.append(kw)
            self.assertFalse(self.debits[-1]["settled"])
            self.assertEqual(self.debits[-1]["charge"],budget.REQUEST_RESERVATION)
            if fail:
                raise TimeoutError()
            return NS(id=str(len(self.calls)),model=kw["model"],choices=[],usage=NS(model_dump=lambda:usage))
        with redirect_stdout(StringIO()):
            return process(store, [(digest(str(i)),str(i)) for i in range(45)],dispatch,self.records.append,"test")

    def test_reservations(self):
        self.assertEqual(self.trial(7),450)
        self.assertEqual(len(self.calls),45)
        self.assertEqual(len(self.debits),90)
        self.assertTrue(self.debits[-1]["settled"])

    def test_failure_never_retries(self):
        with self.assertRaises(RuntimeError):
            self.trial(7,fail=True)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(len(self.debits),1)
        self.assertFalse(self.debits[-1]["settled"])
        self.assertEqual(self.records[0]["status"],"failure")
        with self.assertRaises(RuntimeError):
            self.trial(7,refuse=True)
        self.assertFalse(self.calls)

    def test_stops_before_cap(self):
        with self.assertRaises(RuntimeError):
            self.trial(900000)
        self.assertEqual(len(self.calls),2)

    def test_cumulative_policy_in_dispatch(self):
        from unittest.mock import patch
        import os
        import blind_review_batch as base
        with patch.object(base, "PRIOR", 31_000_000), patch.dict(os.environ, {
                "GITHUB_REPOSITORY": "Tdypositive/Cloud-OpsBench",
                "GITHUB_REF": "refs/heads/research/rca-selective-intervention-2026-12-17"}):
            self.assertEqual(self.trial(7), 450)
            self.assertEqual(len(self.calls), 45)
            with self.assertRaises(RuntimeError):
                self.trial(900000)
            self.assertEqual(len(self.calls), 2)
            os.environ["GITHUB_REF"] = "refs/heads/research/other"
            with self.assertRaises(RuntimeError):
                self.trial(7)
            self.assertFalse(self.calls)
