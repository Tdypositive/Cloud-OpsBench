"""Label-free tests of decision, actual receipt, projection and diagnostic limits."""
from dataclasses import replace
import json
import unittest

from asrs_decision import Candidate, Finding
from cdea import advice_decision
from cdea_candidate_sets import build_sets, comparison_update, temporal_order
from cdea_online_state import MARKER
from diagnostic_effect import contribution, receipt_effect
import test_asrs_creation_certificate as creation
import test_cdea_nway_candidates as nway
import test_cdea_placement_continuation as placement
from test_diagnostic_effect import progress, question, finding


def project(engine):
    body = engine.ledger.project(engine, 3, set())
    return json.JSONDecoder().raw_decode(body.split(MARKER, 1)[1])[0]


class CandidateUpdateTest(unittest.TestCase):
    def test_native_continuation_surfaces_relative_change_once_and_preserves_control(self):
        engine, calls, mocks = placement.fixture()
        with mocks:
            placement.open_prerequisite(engine)
            project(engine)
            returned = placement.acquisition(engine)
            ref = returned["receipt"]["step"]
            packet = project(engine)["candidate_reconsideration"]
            row, = packet["changes"]
            self.assertEqual((row["ref"], row["axis"], row["before"], row["after"]),
                             (ref, "M", "unknown", "supported"))
            self.assertEqual(row["relation"], "multiple_local_mechanisms_supported")
            other, = row["peers"]
            self.assertEqual(other["verdict"], "supported")
            self.assertNotIn(ref, other["refs"])
            view, = placement.parsed(engine)["comparisons"]
            relation = view["displayed_relations"]
            pair = sorted([row["candidate"], other["candidate"]])
            self.assertEqual(relation["coexisting_predicates"], pair)
            self.assertEqual(relation["joint_covers"], [pair])
            self.assertIn(ref, relation["basis_refs"])
            for key in ["event_order", "initiating_change", "upstream_downstream", "mutual_exclusion"]:
                self.assertEqual(packet[key], "unknown")
            self.assertNotIn("relative_comparison_advice", packet)
            self.assertNotIn("candidate_reconsideration", project(engine))
            step = returned["receipt"]
            engine.ledger.append(placement.step(5, step["tool"], step["args"], placement.DEP))
            self.assertNotIn("candidate_reconsideration", project(engine))
            actions = engine.ledger.export(engine.records)["state"]["A"]
            self.assertEqual(actions[-1]["contribution"]["kinds"], ["repeat"])
            self.assertEqual(actions[-2]["contribution"]["kinds"], ["support"])
            self.assertEqual(actions[-3]["contribution"]["dependent_refs"], [ref])
            self.assertEqual(len(calls), 2)

    def test_matching_event_counts_do_not_establish_joint_coverage(self):
        engine, _, mocks = placement.fixture(second_fast=True)
        with mocks:
            placement.open_prerequisite(engine)
            placement.acquisition(engine)
            relation = placement.parsed(engine)["comparisons"][0]["displayed_relations"]
            self.assertTrue(relation["coexisting_predicates"])
            self.assertFalse(relation["joint_covers"])

    def test_missing_template_does_not_create_contrast_or_prerequisite_credit(self):
        engine, _, mocks = placement.fixture(returned="Error: deployment snapshot not available.")
        with mocks:
            placement.open_prerequisite(engine)
            project(engine)
            placement.acquisition(engine)
            self.assertNotIn("candidate_reconsideration", project(engine))
            actions = engine.ledger.export(engine.records)["state"]["A"]
            self.assertEqual(actions[-1]["contribution"]["kinds"], ["unavailable"])
            self.assertFalse(actions[-2]["contribution"]["dependent_refs"])

    def test_linkage_comparison_only_between_witnessed_mechanisms(self):
        fx = nway.TypedCandidateSetTests()
        fx.setUp()
        fx.questions[fx.b]["conditions"]["M"] = nway.finding("supported", [6])
        fx.questions[fx.c]["conditions"]["L"] = nway.finding()
        state = dict(candidate_sets=build_sets(fx.ledger, fx.questions, []))
        a = nway.action("A", fx.c, "M")
        b = nway.action("B", fx.b, "L")
        def pick(probe, limit):
            return advice_decision("compare", [a, probe], limit, candidate_state=state)
        original = advice_decision("compare", [a, b], 9)
        self.assertEqual(original["selected"], a.signature)
        self.assertEqual(pick(b, 0), pick(b, 9))
        selected = pick(b, 0)
        self.assertEqual(selected["selected"], b.signature)
        test, = selected["candidate_value_priority"]["selected_nway_tests"]
        self.assertTrue(test["linkage_between_supported_mechanisms"])
        for kind in ("prerequisite_context", "unknown"):
            ordinary = nway.action("B", fx.b, "L", kind=kind)
            self.assertEqual(pick(ordinary, 9)["selected"], a.signature)
        other = replace(b, candidate_read_capabilities=())
        self.assertEqual(pick(other, 9)["selected"], a.signature)

    def test_refutation_and_conflict_resolution_are_local_not_global(self):
        fx = nway.TypedCandidateSetTests()
        fx.setUp()
        prior = {"a": question(finding("supported", [2])),
                 "b": question(finding("conflict", conflicts=[3, 4]))}
        after = dict(prior, b=question(finding("refuted", negative=[5])))
        change = progress([["b", "M", "conflict", "refuted"]])
        effect = receipt_effect({"Q": prior}, after, change, 5, True, "observed")
        self.assertEqual(contribution(effect)["kinds"], ["conflict_resolved", "local_contrast", "refute"])
        def render(current, observed):
            return comparison_update(build_sets(fx.ledger, current, []),
                                     [dict(ref=5, effect=effect)], [], observed)
        packet = render(after, {1, 2, 3, 4, 5})
        self.assertEqual(packet["changes"][0]["relation"], "local_contrast_not_mutual_exclusion")
        self.assertEqual(packet["mutual_exclusion"], "unknown")
        self.assertIsNone(render(prior, {1, 2, 3, 4, 5}))  # superseded
        self.assertIsNone(render(after, {1, 2, 3, 4}))     # not a trusted source
        self.assertIsNone(render(dict(after, b=question(after["b"]["conditions"]["M"], ["other"])),
                                 {1, 2, 3, 4, 5}))

    def test_relative_linkage_advice_needs_fresh_same_scope_receipt_and_no_unresolved_rival(self):
        fx = nway.TypedCandidateSetTests()
        fx.setUp()
        def q(name, scope, state, witness):
            return {"scope": scope, "conditions": {
                "B": finding("supported", [1]),
                "M": finding("supported", [2]),
                "L": finding(state, [witness] if state == "supported" else [],
                             [witness] if state == "refuted" else []),
                "X": finding(),
            }}
        scope=["fixture_scope","same_incident"]
        start={"a":q("a", scope, "unknown", 3), "b":q("b", scope, "unknown", 3)}
        good={"a":q("a", scope, "supported", 4), "b":q("b", scope, "refuted", 4)}
        delta=progress([["a","L","unknown","supported"],["b","L","unknown","refuted"]])
        def compare(questions, available=4, fresh=True):
            obs = set(range(1,available+1))
            effect=receipt_effect({"Q":start}, questions, delta, 4, fresh, "observed")
            return comparison_update(build_sets(fx.ledger, questions, []),
                                     [dict(ref=4,effect=effect)], [], obs) or {}
        result=compare(good)["relative_comparison_advice"]
        self.assertEqual(result["consider_ahead"],"a")
        self.assertEqual(result["contrast_against"],["b"])
        self.assertEqual(result["new_distinguishing_refs"],[4])
        self.assertEqual(result["shared_linkage_refs"],{"b":[4]})
        for variation in (
              {"a":good["a"],"b":q("b",["foreign"],"refuted",4)},
              {"a":good["a"],"b":q("b",scope,"supported",4)},
              {"a":good["a"],"b":q("b",scope,"refuted",3)},
              dict(good,c=q("c",scope,"unknown",4))):
            self.assertNotIn("relative_comparison_advice",compare(variation))
        blocked=dict(good)
        blocked["b"]={"scope":scope,"conditions":dict(good["b"]["conditions"],
                      X=finding("conflict",conflicts=[3,4]))}
        self.assertNotIn("relative_comparison_advice",compare(blocked))
        self.assertNotIn("relative_comparison_advice",compare(good,available=3))
        self.assertNotIn("relative_comparison_advice",compare(good,fresh=False))

    def test_temporal_order_needs_one_source_and_disjoint_intervals(self):
        fx = creation.CreationCertificateTest()
        fx.setUp()
        rival = Candidate(creation.ACCOUNT+"@app/app", "snapshot",
                          fx.positive, fx.positive, Finding(), Finding())
        rows = [(fx.candidate, fx.info), (rival, dict(fx.info, validator="snapshot_account"))]
        self.assertFalse(temporal_order(rows, {1}))
        order, = temporal_order(rows, {1, 2})
        self.assertEqual(order["earlier"], rival.identity)
        self.assertEqual(order["later"], fx.candidate.identity)
        fx.old["last_displayed_age_seconds"] = [10, 14]
        self.assertFalse(temporal_order(rows, {1, 2}))
        fx.old["last_displayed_age_seconds"] = [99, 101]
        fx.old["source"] = 1
        self.assertFalse(temporal_order(rows, {1, 2}))


if __name__ == "__main__":
    unittest.main()
