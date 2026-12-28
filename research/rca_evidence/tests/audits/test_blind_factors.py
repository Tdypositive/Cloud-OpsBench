"""Synthetic guards for single-factor acquisition and presentation controls."""
import json
import unittest

from blind_factors import build, schedule
from blind_factor_report import evaluate, report
from blind_node_review import INSTRUCTION, digest, dump
from blind_review_scoring import MODEL


class Factors(unittest.TestCase):
    def setUp(self):
        before = dict(question="why", candidates=[dict(id="x"),dict(id="y")],
                      observations=[dict(step=2,spans=[dict(id="E2.0",text="state")])])
        event = dict(tool="DescribeResource",step=-1,status="observed",
                     spans=[dict(id="E-1.3",text="Events:\n  Warning Reason 1m from source\n")])
        b = INSTRUCTION+dump(before)
        c = INSTRUCTION+dump(dict(before, observations=before["observations"]+[event]))
        self.row = dict(case=["g",1], status="observed", prompts=[b,b,c])
        self.card = dict(observation_steps=[2],joint_covers=[["x","y"]],interpretation="instruction")
        self.rows = build([self.row],[self.card])
        self.b,self.c,self.k,self.l = self.rows[0]["prompts"]

    def reply(self,p,choice="x",ref="E2.0"):
        return dict(prompt_sha256=digest(p),response_id="r"+digest(p),status="received",model=MODEL,
                    finish_reason="stop",text=dump(dict(choice=choice,evidence_ids=[ref] if choice else [])),
                    usage=dict(prompt_tokens=3,completion_tokens=2,total_tokens=5,
                               completion_tokens_details=dict(reasoning_tokens=1)))

    def test_preservation(self):
        self.assertEqual(len({self.b,self.c,self.k,self.l}),4)
        body = json.loads(self.k[len(INSTRUCTION):])
        self.assertNotIn("instruction", body.pop("placement_comparison")["interpretation"])
        self.assertEqual(self.c,INSTRUCTION+dump(body))
        self.assertEqual(self.c,build([self.row],[None])[0]["prompts"][2])
        bad = dict(self.row,prompts=[self.b,self.b,self.c.replace("why","other")])
        with self.assertRaises(ValueError):
            build([bad],[self.card])

    def test_timeout_blocks_orphan_comparisons(self):
        failure = dict(prompt_sha256=digest(self.c),model=MODEL,status="failure")
        bank, used, plan = schedule(self.rows,[failure])
        self.assertEqual((bank,used,plan["skipped_without_pair"]),([],[failure],3))
        self.assertEqual(schedule(self.rows,[dict(failure,prompt_sha256=digest(self.b))])[2]["new"],3)

    def test_prior_choice_cannot_select_followups(self):
        plans = [schedule(self.rows,[self.reply(self.c,choice)]) for choice in ("x","y",None)]
        self.assertEqual(plans[0][2],plans[1][2])
        self.assertEqual(plans[0][0],plans[2][0])
        self.assertEqual(len(plans[0][0]),3)
        with self.assertRaises(ValueError):
            report(self.rows,[],plans[0][0],[self.reply(self.c)])

    def test_scoring_and_costs(self):
        past = [self.reply(self.c,"y")]
        fresh = [self.reply(self.b),self.reply(self.k,None),self.reply(self.l,"x","E-1.11")]
        out = evaluate(self.rows,past,fresh,lambda case,c:c["id"]=="x")
        self.assertEqual(out["new_settled"],18)
        self.assertEqual(out["new_provider_tokens"],15)
        self.assertEqual(out["complete"],1)
        self.assertEqual(out["arms"]["lines"]["event_row"],1)
        t = out["contrasts"]
        self.assertEqual(t["events_to_constraints/all"]["wrong_to_abstain"],1)
        self.assertEqual(t["events_to_lines/with_history"]["case_delta"],1)
        self.assertEqual(t["expanded_to_events/all"]["right_to_wrong"],1)
        with self.assertRaises(ValueError):
            evaluate(self.rows,past,[dict(fresh[0],response_id=past[0]["response_id"])],lambda c,p:True)

    def test_headers_and_partial_results(self):
        result = evaluate(self.rows,[],[self.reply(self.l,ref="E-1.3")],lambda c,p:True)
        self.assertEqual(result["arms"]["lines"]["non_event_line"],1)
        self.assertIsNone(result["contrasts"]["events_to_lines/all"]["case_delta"])


class Accounting(unittest.TestCase):
    def exercise(self, cost=12000, timeout=False, rejected=False, duplicate=False):
        from contextlib import redirect_stdout
        from io import StringIO
        from types import SimpleNamespace as NS
        import blind_factor_batch as batch
        self.sent, self.logs, self.debits = [], {}, []
        bank = [(digest(str(i)),str(i)) for i in range(batch.COUNT)]
        def commit():
            rows = store.doc["batches"][-1]["rows"]
            self.debits.append(sum(r["charge"] for r in rows))
            if rejected:
                raise RuntimeError("Unconfirmed write")
        store = NS(doc=dict(limit=30_000_000,batches=[]),commit=commit)
        self.store = store
        def send(**kw):
            i = int(kw["messages"][0]["content"])
            self.sent.append(i)
            if timeout and not i:
                raise TimeoutError()
            usage = dict(prompt_tokens=cost-2,completion_tokens=2,total_tokens=cost,
                         completion_tokens_details=dict(reasoning_tokens=0))
            return NS(model=MODEL,id="same" if duplicate else str(i),choices=[],usage=NS(model_dump=lambda:usage))
        with redirect_stdout(StringIO()):
            return batch.dispatch(store,bank,send,self.logs.__setitem__,"fixture",set())

    def test_settlement(self):
        self.assertEqual(self.exercise(),48*12000)
        self.assertEqual(sorted(self.sent),list(range(48)))
        self.assertEqual(sorted(self.logs),list(range(48)))
        self.assertEqual(len(self.debits),96)
        self.assertLessEqual(max(self.debits),5_000_000)

    def test_ambiguous_write_blocks_provider(self):
        with self.assertRaises(RuntimeError):
            self.exercise(rejected=True)
        self.assertFalse(self.sent)

    def test_timeout_drains_inflight(self):
        with self.assertRaises(RuntimeError):
            self.exercise(timeout=True)
        rows = self.store.doc["batches"][-1]["rows"]
        self.assertEqual(self.sent.count(0),1)
        self.assertEqual(sum(not r["settled"] for r in rows),1)
        self.assertEqual(rows[0]["charge"],1_385_024)
        self.assertEqual(len(self.logs),len(self.sent))

    def test_budget_blocks_even_with_permitted_count(self):
        with self.assertRaises(RuntimeError):
            self.exercise(cost=1_250_000)
        self.assertEqual(len(self.sent),3)
        self.assertLessEqual(max(self.debits),5_000_000)

    def test_repeated_response_id_cannot_settle_twice(self):
        with self.assertRaises(RuntimeError):
            self.exercise(duplicate=True)
        self.assertEqual(sum(r["settled"] for r in self.store.doc["batches"][-1]["rows"]),1)
