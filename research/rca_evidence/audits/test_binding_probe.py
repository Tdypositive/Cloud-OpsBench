"""Synthetic invariants for the isolated binding probe. No benchmark fixtures."""
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import Mock
from pydantic import BaseModel
from binding_batch import eligible
from binding_probe import binding_choices, wrap


class App(BaseModel):
    app_name: str


class Tests(TestCase):
    def setUp(self):
        self.make("plum")

    def make(self, app):
        self.registry = {k:NS(args_schema=App) for k in ("List", "Describe", "Inspect")}
        self.step = NS(step_id=1, action_input={"app_name":app},
                       observation="Current application " + app, action_type="tool")
        self.entry = dict(step=1, tool="List", args=self.step.action_input,
                          observation_sha256="current", status="observed", error=None)
        self.offers = [dict(tool=tool,arguments={"app_name":app},basis=1,
                            supports="Binding is present", challenges="No independent binding")
                       for tool in ("Inspect","Describe")]
        self.info = dict(next_checks=self.offers, next_check_obligations=["B"],
                         advisor_read_alternatives=[[o] for o in self.offers])
        self.values = {m+"@app/"+app:dict.fromkeys("BMLX","unknown") for m in ("delay","overload")}
        self.ledger = NS(entries=[self.entry], steps=[self.step],namespace="test",
                         state={"V":self.values},
                         evaluated=[(NS(identity=h),self.info) for h in self.values])
        self.agent = NS(ledger=self.ledger,registry=self.registry,records=[],_dispatch=Mock(return_value=None))

    def choices(self):
        return binding_choices(self.ledger,self.registry,self.step)

    def run_probe(self, reverse=False, mode="ordinary", remaining=5):
        events = []
        wrap(lambda *args:None,events,reverse)(self.agent,[self.step],remaining,dict(mode=mode))
        return events

    def test_shared_and_order_independent(self):
        self.assertEqual(len(self.choices()),2)
        self.assertTrue(all(h == set(self.values) for _,h,_ in self.choices().values()))
        self.ledger.evaluated.reverse()
        self.info["advisor_read_alternatives"].reverse()
        self.run_probe()
        self.agent._dispatch.assert_called_once()
        self.assertEqual(self.agent._dispatch.call_args.args[2]["tool"],"Describe")
        self.make("pear")
        self.run_probe()
        self.assertEqual(self.agent._dispatch.call_args.args[2]["tool"],"Describe")
        self.run_probe(reverse=True)
        self.assertEqual(self.agent._dispatch.call_args.args[2]["tool"],"Inspect")

    def test_no_budget_in_ranking(self):
        a, = self.run_probe(remaining=0)
        b, = self.run_probe(remaining=100)
        self.assertEqual(a["selected_signature"],b["selected_signature"])

    def test_suppression(self):
        self.assertEqual(self.run_probe(mode="yield"),[])
        self.entry["error"]="unavailable"
        self.assertFalse(self.choices())
        self.entry["error"]=None
        self.entry["step"]=2
        self.assertFalse(self.choices())

    def test_prior_read_retains_other_option(self):
        self.ledger.entries.insert(0,dict(self.entry,step=-1,tool="Inspect"))
        self.ledger.steps.insert(0,self.step)
        self.assertEqual([c.tool for c,_,_ in self.choices().values()],["Describe"])
        self.ledger.entries[0]["tool"]="List"
        self.assertFalse(self.choices())

    def test_conflict_and_withdrawal(self):
        next(iter(self.values.values()))["B"]="conflict"
        self.assertFalse(self.choices())
        self.values.clear()
        self.assertFalse(self.choices())

    def test_singleton_only(self):
        self.info["advisor_read_alternatives"]=[self.offers]
        self.assertFalse(self.choices())
        self.info["advisor_read_alternatives"]=[[o] for o in self.offers]
        self.info["read_goal_kind"]="context_only"
        self.assertFalse(self.choices())

    def test_wrong_scope_and_missing_anchor(self):
        self.offers[0]["arguments"]["app_name"]="other"
        self.offers[1]["basis"]=7
        self.assertFalse(self.choices())

    def test_do_not_displace_prior_action(self):
        def occupied(*args):
            self.ledger.entries.append(dict(self.entry,step=-1))
        wrap(occupied,[])(self.agent,[self.step],1,dict(mode="ordinary"))
        self.agent._dispatch.assert_not_called()

    def batch(self):
        receipt = dict(self.entry, step=-1, observation_sha256="automatic")
        self.ledger.entries.append(receipt)
        self.ledger.steps.append(NS(step_id=-1,action_input=self.step.action_input,observation="new"))
        return [dict(read=dict(receipt=receipt),trigger="original")]

    def test_auto_anchors_and_visibility(self):
        fresh = self.batch()
        self.assertEqual(len(eligible(self.agent,fresh,{1,-1})),2)
        self.assertFalse(eligible(self.agent,fresh,{1}))
        self.assertFalse(eligible(self.agent,fresh,{-1}))
        self.assertFalse(eligible(self.agent,[]))

    def test_no_chaining_same_intervention(self):
        fresh = self.batch()
        fresh[0]["trigger"] = "independent_binding_probe"
        self.assertFalse(eligible(self.agent,fresh))

    def test_stale_record_and_automatic_repeat(self):
        fresh = self.batch()
        self.assertFalse(eligible(self.agent,[dict(read=dict(receipt=self.entry))]))
        self.ledger.entries[-1]["observation_sha256"]="current"
        self.assertFalse(eligible(self.agent,fresh))

    def test_no_automatic_retry_on_failure(self):
        fresh = self.batch()
        self.ledger.entries[-1]["error"]="unavailable"
        self.assertFalse(eligible(self.agent,fresh))

    def test_binding_already_resolved(self):
        fresh = self.batch()
        for v in self.values.values():
            v["B"]="supported"
        self.assertFalse(eligible(self.agent,fresh))
