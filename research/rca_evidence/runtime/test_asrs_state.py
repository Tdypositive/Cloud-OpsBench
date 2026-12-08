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
        self.assertEqual(self.state(row,self.plan(budget=False))["acquisition"],Acquisition.BUDGET_BLOCKED)
        self.assertEqual(self.state(row,self.plan(),models=1)["acquisition"],Acquisition.BUDGET_BLOCKED)
        self.assertEqual(self.state(row,self.plan(joint=False))["acquisition"],Acquisition.JOINT_BUDGET_BLOCKED)
        self.assertEqual(self.state(row,self.plan(discovery=True))["acquisition"],Acquisition.DEPENDENCY_DISCOVERY)
    def test_conflict_and_refutation_not_resolved_by_available_read(self):
        for finding,expected in ((Finding(negative=frozenset({2})),Acquisition.REFUTED),
                (Finding(source_conflicts=frozenset({2,3})),Acquisition.CONFLICT)):
            self.assertEqual(self.state(self.row(mechanism=finding),self.plan())["acquisition"],expected)


if __name__=="__main__":
    unittest.main()
