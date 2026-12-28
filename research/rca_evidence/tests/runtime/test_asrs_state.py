import unittest
from asrs_decision import Candidate, Finding
from asrs_state import Acquisition, snapshot_state


class UnifiedStateTest(unittest.TestCase):
    def row(self, mechanism=Finding(), exclusion=Finding(), info=None):
        return Candidate("test@app/example","snapshot",Finding(frozenset({1})),
                         mechanism,Finding(),exclusion), info or {}
    def plan(self, *, admitted=True, budget=True, joint=True, discovery=False):
        return {"candidate_read_sets":[{"candidate":"test@app/example",
            "nominal_reads_to_current_batch":1 if admitted else None,
            "within_budget":budget and admitted,
            "read_scope":"identity_discovery" if discovery else "local_condition"}],
            "distinct_read_batches":[{"candidates":["test@app/example"],
                                      "jointly_admitted_reads":["read"] if joint else []}]}
    def state(self,row,plan=None,models=3):
        return snapshot_state([row],plan or {},tool_remaining=2,model_remaining=models)["candidates"][0]
    def test_logic_and_provenance_independent_of_acquisition(self):
        row=self.row(info={"competition_scope_key":["captured","demo"],"next_checks":[{}]})
        state=self.state(row,self.plan())
        self.assertEqual(state["conditions"]["B"]["positive"],[1])
        self.assertEqual(state["conditions"]["M"]["verdict"],"unknown")
        self.assertEqual(state["scope_key"],["captured","demo"])
        self.assertEqual(state["acquisition"],Acquisition.CURRENT_BATCH_REACHABLE)
    def test_unknown_is_not_source_unavailability(self):
        self.assertEqual(self.state(self.row())["acquisition"],Acquisition.NO_VALIDATED_OFFER)
        self.assertEqual(self.state(self.row(info={"next_checks":[{}]}))["acquisition"],Acquisition.NOT_ASSESSED)
        self.assertEqual(self.state(self.row(),self.plan(admitted=False))["acquisition"],Acquisition.NO_ADMITTED_BATCH)
    def test_budget_and_dependencies_remain_distinct(self):
        row=self.row()
        self.assertEqual(self.state(row,self.plan(budget=False))["acquisition"],Acquisition.CURRENT_BATCH_REACHABLE)
        self.assertEqual(self.state(row,self.plan(),models=1)["acquisition"],Acquisition.CURRENT_BATCH_REACHABLE)
        self.assertEqual(self.state(row,self.plan(joint=False))["acquisition"],Acquisition.NOT_IN_ACTION_POOL)
        self.assertEqual(self.state(row,self.plan(discovery=True))["acquisition"],Acquisition.DEPENDENCY_DISCOVERY)
    def test_conflict_and_refutation_not_resolved_by_available_read(self):
        for finding,expected in ((Finding(negative=frozenset({2})),Acquisition.REFUTED),
                (Finding(source_conflicts=frozenset({2,3})),Acquisition.CONFLICT)):
            self.assertEqual(self.state(self.row(mechanism=finding),self.plan())["acquisition"],expected)


    def test_condition_targets_are_declared_not_inferred_from_unknown(self):
        plan=self.plan()
        group=plan["candidate_read_sets"][0]
        group.update(condition_targets=["M"],read_signatures=["read"],required_together=True)
        plan["pool"]=[{"signature":"read","already_attempted":False}]
        result=self.state(self.row(),plan)
        obligations=result["obligations"]["conditions"]
        self.assertEqual(obligations["B"]["acquisition"],Acquisition.ACQUIRED)
        self.assertEqual(obligations["M"]["acquisition"],Acquisition.CURRENT_BATCH_REACHABLE)
        self.assertEqual(obligations["L"]["acquisition"],Acquisition.NOT_ASSESSED)
        self.assertEqual(result["conditions"]["M"]["verdict"],"unknown")
        plan["pool"]=[]
        self.assertEqual(self.state(self.row(),plan)["obligations"]["conditions"]["M"]["acquisition"],
                         Acquisition.NOT_IN_ACTION_POOL)

    def test_native_path_limits_are_not_budget_or_logic_verdicts(self):
        row=self.row(info={"native_condition_limits":{"M":"no_validated_native_path",
                                                     "L":"no_validated_native_path"}})
        plan=self.plan()
        result=self.state(row,plan)
        self.assertEqual(result["conditions"]["M"]["verdict"],"unknown")
        self.assertEqual(result["obligations"]["conditions"]["M"]["acquisition"],
                         Acquisition.NO_VALIDATED_NATIVE_PATH)
        plan["candidate_read_sets"][0].update(condition_targets=["M"],read_signatures=["read"],
                                               required_together=False)
        self.assertEqual(self.state(row,plan)["obligations"]["conditions"]["M"]["acquisition"],
                         Acquisition.CURRENT_BATCH_REACHABLE)

    def test_required_batch_and_local_discrimination_stay_separate(self):
        plan=self.plan()
        group=plan["candidate_read_sets"][0]
        group.update(condition_targets=["L"],read_signatures=["read","second"],required_together=True)
        plan["pool"]=[{"signature":"read"}]
        plan["local_discrimination_read"]={"candidate":"test@app/example","kind":"component_state"}
        plan["selected"]="read"
        state=self.state(self.row(),plan)
        self.assertEqual(state["obligations"]["conditions"]["L"]["acquisition"],Acquisition.NOT_IN_ACTION_POOL)
        self.assertEqual(state["obligations"]["conditions"]["X"]["acquisition"],Acquisition.COMPETITION_PENDING)
        self.assertEqual(state["conditions"]["X"]["verdict"],"unknown")
        self.assertTrue(state["obligations"]["local_discrimination_read"])
        self.assertTrue(self.state(self.row(),plan,models=0)["obligations"]["local_discrimination_read"])


if __name__=="__main__":
    unittest.main()
