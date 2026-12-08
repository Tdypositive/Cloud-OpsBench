"""Bounded evidence qualification regressions on actual ledger validators."""
import unittest
import test_asrs_workload
from asrs_snapshot import evaluate_snapshot_candidates
from asrs_bounded import graded_decide, bounded_certificate
from asrs_decision import Candidate, Finding, decide
from asrs_workload import PROTOCOL, SELECTOR, PORT
from dataclasses import replace


class BoundedTest(unittest.TestCase):
    def fixture(self, **kwargs):
        f = test_asrs_workload.WorkloadTest()
        f.setUp()
        f.append("pods", f.name, f.running)
        f.owners()
        f.service(**kwargs)
        return f

    def rows(self, fixture, cause):
        return evaluate_snapshot_candidates(fixture.ledger,
            [{"root_cause": cause, "fault_object": "app/app"}], None, {})

    def gate(self, rows, cause, **kwargs):
        return graded_decide(rows, proposed=cause+"@app/app", format_valid=True,
            **(dict(remaining_tools=0, remaining_models=0) | kwargs))

    def test_bound_route_protocol_has_independent_local_counterwitnesses(self):
        rows = self.rows(self.fixture(proto="UDP"), PROTOCOL)
        result = self.gate(rows, PROTOCOL)
        self.assertEqual(result["terminal_status"], "resolved_bounded_local")
        self.assertEqual(result["decision"], "accept")
        self.assertEqual(result["conditions"][PROTOCOL+"@app/app"]["X"], "unknown")
        proof = result["bounded_certificate"]
        self.assertEqual(proof["X_local"], "supported")
        self.assertEqual(set(proof["rival_counterwitnesses"]), {PORT, SELECTOR})
        self.assertEqual(proof["coverage_refs"], [1,2,3,4])
        strict = decide([c for c, _ in rows], scope="snapshot", proposed=PROTOCOL+"@app/app",
                        format_valid=True, remaining_tools=0, remaining_models=0)
        self.assertEqual(strict["decision"], "abstain")

    def test_selector_local_effect_is_provisional_not_native_accept(self):
        rows = self.rows(self.fixture(selector="application=app",endpoint=""), SELECTOR)
        result = self.gate(rows, SELECTOR)
        self.assertEqual(result["terminal_status"], "provisionally_resolved")
        self.assertEqual(result["decision"], "abstain")
        self.assertIsNone(result["bounded_certificate"])
        self.assertEqual(result["provisional_candidate"], SELECTOR+"@app/app")
        self.assertEqual(self.gate(rows, SELECTOR, remaining_tools=1, remaining_models=2,
                        next_action={"tool":"example"}, next_action_model_cost=2)["terminal_status"],
                         "need_more_evidence")

    def test_port_listener_absence_not_inferred(self):
        rows = self.rows(self.fixture(port=8081,endpoint="10.0.0.1:8081"), PORT)
        result = self.gate(rows, PORT)
        self.assertEqual(result["terminal_status"], "stalled")
        self.assertIsNone(result["bounded_certificate"])

    def test_positive_cross_scope_rival_blocks_even_bounded_accept(self):
        rows = self.rows(self.fixture(proto="UDP"), PROTOCOL)
        positive = Finding(frozenset({1}))
        rows.append((Candidate("other_cause@app/other", "snapshot", positive,positive,Finding(),Finding()),
                     {"competition_scope_key":["other"],"candidate_source":"draft"}))
        result = self.gate(rows, PROTOCOL)
        self.assertEqual(result["terminal_status"], "stalled")
        self.assertEqual(result["material_rivals"], ["other_cause@app/other"])

    def test_missing_rival_witness_and_wrong_scope_do_not_certify(self):
        lead, info = self.rows(self.fixture(proto="UDP"), PROTOCOL)[0]
        proof = dict(info["bounded_discrimination"])
        proof["rival_counterwitnesses"] = {SELECTOR:proof["rival_counterwitnesses"][SELECTOR]}
        self.assertIsNone(bounded_certificate(lead, dict(info,bounded_discrimination=proof)))
        self.assertIsNone(bounded_certificate(lead, dict(info,competition_scope_key=None)))
        self.assertIsNone(bounded_certificate(lead, dict(info,validator="uncovered")))
        self.assertIsNone(bounded_certificate(replace(lead, linkage=Finding()), info))

    def test_conflicting_evidence_never_provisional_or_accepted(self):
        f = self.fixture(proto="UDP")
        f.service(proto="TCP")
        result = self.gate(self.rows(f, PROTOCOL), PROTOCOL)
        self.assertEqual(result["terminal_status"], "stalled")
        self.assertEqual(result["decision"], "abstain")


if __name__ == "__main__":
    unittest.main()
