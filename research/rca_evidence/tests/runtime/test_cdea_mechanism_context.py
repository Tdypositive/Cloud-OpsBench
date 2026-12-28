"""Case-independent contracts for CDEA mechanism-directed evidence."""
from dataclasses import dataclass
from types import SimpleNamespace
import unittest

from cdea_mechanism_context import mechanism_pool, acquisition_basis, comparison_context


@dataclass(frozen=True)
class Check:
    signature: str
    role: str = "test"
    read_groups: tuple = ()
    decision_groups: tuple = ()
    condition_groups: tuple = ()
    competition_groups: tuple = ()
    evidence_refs: tuple = (1,)


def group(*members):
    goal = frozenset(members)
    return goal, goal


def check(name, batch, kind=None, *, decision=False, competition=False):
    return Check(name, read_groups=(batch,),
                 decision_groups=(batch,) if decision else (),
                 condition_groups=((*batch, kind),) if kind else (),
                 competition_groups=((*batch, ("hypothesis-a", "hypothesis-b")),)
                 if competition else ())


def receipt(ref, status="observed"):
    return {"step": ref, "status": status, "error": None}


def record(r, refs=(1,)):
    return {"read": {"status": "read", "receipt": r},
            "selected_basis": {"basis_refs": list(refs), "declared_tests": ["M"]}}


class MechanismContextTests(unittest.TestCase):
    def test_mechanism_and_linkage_precede_coverage(self):
        a, b, c = check("a", group("a"), "B"), check("b", group("b"), "M"), check("c", group("c"), "L")
        selected, reason = mechanism_pool([a, b, c], 1)
        self.assertEqual([x.signature for x in selected], ["b", "c"])
        self.assertEqual(reason, "complete_declared_mechanism_or_linkage_tests")

    def test_joint_batch_not_split(self):
        batch = group("a", "b")
        a, b, c = check("a", batch, "M"), check("b", batch), check("c", group("c"), "B")
        self.assertEqual([x.signature for x in mechanism_pool([a, b, c], 2)[0]], ["a", "b"])
        self.assertEqual(mechanism_pool([a, b, c], 1), mechanism_pool([a, b, c], 2))
        self.assertEqual(mechanism_pool([a, c], 2)[0], [a, c])

    def test_preserve_competition_policy(self):
        a, b = check("a", group("a"), "M"), check("b", group("b"), "B", competition=True)
        self.assertEqual(mechanism_pool([a, b], 2), ([a, b], "preserve_joint_competition_policy"))

    def test_preserve_declared_decision(self):
        a, b, c = check("a", group("a"), "M"), check("b", group("b"), decision=True), check("c", group("c"), "B")
        self.assertEqual([x.signature for x in mechanism_pool([a, b, c], 2)[0]], ["a", "b"])

    def test_remove_unrelated_group_without_mutation(self):
        a, b = group("a"), group("a", "b")
        original = Check("a", read_groups=(a, b), condition_groups=((*a, "B"), (*b, "M")))
        other = check("b", b)
        selected, _ = mechanism_pool([original, other], 2)
        self.assertEqual(selected[0].read_groups, (b,))
        self.assertEqual(original.read_groups, (a, b))
        self.assertEqual(acquisition_basis(selected[0])["declared_tests"], ["M"])

    def test_missing_group_membership_is_not_complete(self):
        a, b = group("a", "b"), group("b")
        first, second = check("a", a, "M"), check("b", b, "B")
        self.assertEqual(mechanism_pool([first, second], 2)[0], [first, second])

    def test_observed_reference_provenance_only(self):
        origin, good, failed = receipt(1), receipt(-1), receipt(-2, "error")
        ledger = SimpleNamespace(entries=[origin, good, failed])
        prompt = comparison_context(ledger, [record(good), record(failed), record(receipt(-3))])
        self.assertIn('"receipt":-1', prompt)
        self.assertNotIn('"receipt":-2', prompt)
        self.assertNotIn('"receipt":-3', prompt)
        self.assertIn("not causal edges", prompt)

    def test_unavailable_basis_and_mismatched_receipt(self):
        origin, good = receipt(1), receipt(-1)
        ledger = SimpleNamespace(entries=[origin, good])
        self.assertNotIn('"receipt":', comparison_context(ledger, [record(good, (99,))]))
        self.assertNotIn('"receipt":', comparison_context(ledger, [record(good | {"error": "x"})]))

    def test_pointer_limit_and_empty_ledger(self):
        origin = receipt(1)
        values = [receipt(-i) for i in range(1, 8)]
        prompt = comparison_context(SimpleNamespace(entries=[origin, *values]), [record(r) for r in values])
        self.assertEqual(prompt.count('"receipt":'), 4)
        self.assertIn('"receipt":-7', prompt)
        self.assertNotIn('"receipt":-1', prompt)
        self.assertEqual(comparison_context(SimpleNamespace(entries=[]), []), "")


class LocalEvidenceViewTests(unittest.TestCase):
    def candidate(self, identity, *, source="observed", binding=(1,), mechanism=(), counter=(), conflicts=()):
        from asrs_decision import Candidate, Finding
        return (Candidate(identity, "snapshot", Finding(frozenset(binding)),
                          Finding(frozenset(mechanism), frozenset(counter), frozenset(conflicts)),
                          Finding(), Finding(frozenset({999}))), {"candidate_source": source})

    def test_local_index_preserves_polarity_and_excludes_stop_result(self):
        from cdea_mechanism_context import local_evidence_view, local_evidence_prompt
        ledger = SimpleNamespace(entries=[receipt(1), receipt(2), receipt(3), receipt(4, "error")])
        view = local_evidence_view([
            self.candidate("b", mechanism=(2, 4, 88), counter=(3,), conflicts=(2,)),
            self.candidate("a", source="draft")], ledger)
        self.assertEqual([r["hypothesis"] for r in view["hypotheses"]], ["b"])
        tests = view["hypotheses"][0]["local_test_receipts"]
        self.assertEqual(tests["object"], {"support_refs": [1]})
        self.assertEqual(tests["mechanism"], {"support_refs": [2], "support_refs_unverified_count": 2,
                                             "counter_refs": [3], "conflict_refs": [2]})
        self.assertEqual(tests["symptom_link"], {})
        self.assertNotIn("999", local_evidence_prompt(view))
        self.assertIn("not candidate ranking", view["scope"].replace("_", " "))

    def test_empty_and_bounded_view(self):
        from cdea_mechanism_context import local_evidence_view, local_evidence_prompt, MAX_COMPARISON_ROWS
        ledger = SimpleNamespace(entries=[receipt(1)])
        self.assertEqual(local_evidence_prompt(local_evidence_view([], ledger)), "")
        rows = [self.candidate(str(i)) for i in range(20)]
        view = local_evidence_view(rows, ledger)
        self.assertEqual(len(view["hypotheses"]), MAX_COMPARISON_ROWS)
        self.assertEqual(view["additional_hypotheses_not_indexed"], 20-MAX_COMPARISON_ROWS)

    def test_no_valid_receipts_does_not_fabricate_reference(self):
        from cdea_mechanism_context import local_evidence_view
        view = local_evidence_view([self.candidate("a", binding=(2,))],
                                   SimpleNamespace(entries=[receipt(2, "error")]))
        self.assertEqual(view["hypotheses"][0]["local_test_receipts"]["object"],
                         {"support_refs_unverified_count": 1})

    def test_identical_identity_only_hypotheses_add_no_discrimination(self):
        from cdea_mechanism_context import local_evidence_view, local_evidence_prompt
        ledger=SimpleNamespace(entries=[receipt(1),receipt(2)])
        rows=[self.candidate("a@app/demo"),self.candidate("b@app/demo")]
        view=local_evidence_view(rows,ledger)
        self.assertEqual(len(view["hypotheses"]),2)
        self.assertEqual(local_evidence_prompt(view),"")
        self.assertTrue(local_evidence_prompt(local_evidence_view(
            [rows[0],self.candidate("b@app/other")],ledger)))
        self.assertTrue(local_evidence_prompt(local_evidence_view(
            [rows[0],self.candidate("b@app/demo",binding=(2,))],ledger)))
        self.assertTrue(local_evidence_prompt(local_evidence_view(
            [rows[0],self.candidate("b@app/demo",mechanism=(2,))],ledger)))
        self.assertTrue(local_evidence_prompt(local_evidence_view(
            [rows[0],self.candidate("b@app/demo",counter=(2,))],ledger)))
        self.assertTrue(local_evidence_prompt(local_evidence_view(
            [rows[0],self.candidate("b@app/demo",conflicts=(2,))],ledger)))
        self.assertTrue(local_evidence_prompt(dict(view,additional_hypotheses_not_indexed=1)))
        self.assertEqual(len(ledger.entries),2)

    def test_early_recovery_uses_existing_version_guard(self):
        from unittest.mock import patch
        from native_cdea_acquisition import NativeCDEA
        planner = NativeCDEA(SimpleNamespace(entries=[]), SimpleNamespace(remaining=3), {}, None, {})
        reason = "repeated_receipt_reuse_without_new_evidence"
        with (patch("native_cdea_acquisition.cdea_evidence_version", return_value=frozenset({"v1"})),
              patch.object(planner, "_acquire", return_value={"status": "read"}) as acquire):
            self.assertEqual(planner.recover(reason, 4), {"status": "read"})
            self.assertIsNone(planner.recover(reason, 4))
            self.assertEqual(acquire.call_count, 1)
            self.assertTrue(acquire.call_args.kwargs["recovery"])
        self.assertEqual(planner.records[0]["progress_reason"], reason)


if __name__ == "__main__":
    unittest.main()
