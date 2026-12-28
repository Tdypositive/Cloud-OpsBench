"""Synthetic tests of diagnostic interfaces without benchmark inputs."""
import json
import unittest
from types import SimpleNamespace

from advisor_plan import obligation_identity
from asrs_decision import Candidate, Finding, decide
from asrs_performance import APP_CAUSES, performance_conditions
from cdea import Action, Branch, Question, select
from evidence_ledger import EvidenceLedger


class DecisionBoundaries(unittest.TestCase):
    def test_declared_binding_and_scope(self):
        ns="zone-a"
        ledger=EvidenceLedger(ns)
        row=dict(type="Service", name="api-x", status="ABNORMAL",
                 time_range="2026-02-01 02:00:00 ~ 2026-02-01 02:01:00",
                 evidence=["RESOURCE_SATURATION [cpu_cfs] | Val=2s throttled"])
        ledger.append(SimpleNamespace(step_id=1, action_name="GetAlerts", action_input={},
            observation=json.dumps(dict(status="has_anomalies",alert_count=1,alerts=[row])), error=None))
        pairs=[performance_conditions(ledger,dict(root_cause=c,fault_object="app/api-x"),
                                      observable=True) for c in APP_CAUSES]
        keys={obligation_identity(c,d,{"B"},ns) for c,d in pairs}
        self.assertEqual(len(keys),1)
        c,d=pairs[0]
        self.assertEqual(c.conditions["B"],"unknown")
        self.assertTrue(d["advisor_read_alternatives"])
        for axes in ({"M"},{"L"},{"B","M"}):
            self.assertEqual(obligation_identity(c,d,axes,ns),c.identity)
        for claim in (None, {}, dict(d["shared_binding"],target="app/elsewhere"),
                      dict(d["shared_binding"],scope="other"),
                      dict(d["shared_binding"],namespace="zone-b")):
            self.assertEqual(obligation_identity(c,dict(d,shared_binding=claim),{"B"},ns),c.identity)
        self.assertNotIn(obligation_identity(c,dict(d,validator="independent"),{"B"},ns),keys)

    def test_opaque_mechanisms(self):
        for ns,obj in [("north","x"),("south","y")]:
            claim=dict(scope="live",namespace=ns,target=obj,predicate="same_object")
            info=dict(validator="opaque",shared_binding=claim)
            keys=set()
            for cause in ("unseen-one","unseen-two"):
                c=Candidate(cause+"@"+obj,"live",*[Finding() for _ in range(4)])
                keys.add(obligation_identity(c,info,{"B"},ns))
            self.assertEqual(len(keys),1)

    def test_rename_preserves_strict_preferences_and_stop(self):
        yes=Finding(frozenset({1}))
        for name,peer in [("alpha","zulu"),("zulu","alpha")]:
            q=Question("probe",(Branch("first",frozenset({"x"}),""),
                                Branch("second",frozenset({"y"}),"")))
            pool=[Action(name,frozenset({"x","y"})),Action(peer,frozenset({"x"}))]
            for order in (pool,pool[::-1]):
                for remaining in (0,1,100):
                    self.assertEqual(select(q,set(),order,set(),remaining,"cdea")["selected"],name)
            for exclusion,expected in [(yes,"accept"),(Finding(),"continue"),
                                       (Finding(source_conflicts=frozenset({1})),"continue")]:
                c=Candidate(name,"s",yes,yes,yes,exclusion)
                result=decide([c],scope="s",proposed=name,format_valid=True,next_action=peer)
                self.assertEqual(result["decision"],expected)
