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
        self.assertEqual(mechanism_pool([a, b, c], 1)[0], [a, b, c])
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


if __name__ == "__main__":
    unittest.main()
