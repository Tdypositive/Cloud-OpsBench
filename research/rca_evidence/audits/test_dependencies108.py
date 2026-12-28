from copy import deepcopy
import json
from types import SimpleNamespace as NS
from unittest import TestCase
from unittest.mock import patch

from combination108 import verified
from dependencies108 import composition, parameter
from identity108 import verify
from test_forecast103 import sample
from test_lifecycle104 import REGISTRY, wire


def fixture(names=("a", "b")):
    scope = ("incident", "item")
    left, right = wire("item"), wire("context")
    state, targets, checks, records = [], [], [], []
    for name in names:
        info = dict(
            candidate=name,
            competition_scope_key=scope,
            candidate_source="observed",
            next_check_obligations=["B"],
            next_checks=[left],
            advisor_read_batch=[left, right],
        )
        records.append((NS(identity=name), info))
        target = dict(candidate=name, scope=scope, axis="B")
        targets.append(target)
        checks.append(left)
        state.extend(
            [
                dict(target, verdict="unknown", status="actionable", checks=[left]),
                dict(target, axis="M", verdict="unknown", status="open", refs=[]),
            ]
        )
    ledger = NS(
        namespace="demo",
        evaluated=records,
        entries=[dict(step=1, status="observed", tool="List", args={})],
        steps=[NS(action_input={}, observation="item context")],
        gap_history=NS(snapshot=lambda: state),
    )
    plan = dict(
        native=1,
        reason="selected",
        targets=targets,
        checks=checks,
        tool="Inspect",
        arguments={"name": "item"},
    )
    return ledger, plan


class Composition(TestCase):
    def test_read_only_and_single_credit(self):
        l, p = fixture()
        original = deepcopy((l.entries, l.evaluated, p))
        result = composition(l, p, REGISTRY)
        self.assertEqual(original, (l.entries, l.evaluated, p))
        self.assertEqual(result["candidates"], ["a", "b"])
        for _, i in l.evaluated:
            i["advisor_read_batch"].reverse()
        l.evaluated.reverse()
        p["targets"].reverse()
        self.assertEqual(result, composition(l, p, REGISTRY))

    def test_not_a_shared_count_rule(self):
        l, p = fixture(("renamed",))
        self.assertEqual(composition(l, p, REGISTRY)["candidates"], ["renamed"])
        for _, i in l.evaluated:
            i.pop("advisor_read_batch")
        self.assertIsNone(composition(l, p, REGISTRY))

    def test_reject_ambiguous_and_cyclic(self):
        l, p = fixture()
        l.steps[0].observation += " third"
        l.evaluated[0][1]["advisor_read_batch"][1] = wire("third")
        self.assertIsNone(composition(l, p, REGISTRY))
        for _, i in l.evaluated:
            i["advisor_read_batch"][1] = wire("item")
        self.assertIsNone(composition(l, p, REGISTRY))

    def test_candidate_scope_and_origin(self):
        for update in [
            dict(candidate_source="inferred"),
            dict(competition_scope_key=("other",)),
            dict(next_check_obligations=[]),
            dict(candidate="other"),
            dict(read_goal_kind="context_only"),
        ]:
            l, p = fixture(("a",))
            l.evaluated[0][1].update(update)
            self.assertIsNone(composition(l, p, REGISTRY))
        l, p = fixture()
        p["targets"][1]["scope"] = ("other",)
        self.assertIsNone(composition(l, p, REGISTRY))

    def test_reject_attempt_conflict_stale_or_unverified(self):
        for change in ("attempt", "conflict", "stale", "invalid", "absent", "failed", "veto"):
            l, p = fixture(("a",))
            if change == "attempt":
                l.entries[0].update(tool="Inspect", args=dict(name="context"))
            elif change == "conflict":
                l.gap_history.snapshot()[1].update(status="conflict")
            elif change == "stale":
                p["native"] = 2
            elif change == "invalid":
                l.evaluated[0][1]["advisor_read_batch"][1]["basis"] = 2
            elif change == "absent":
                l.steps[0].observation = "item"
            elif change == "failed":
                l.entries[0]["error"] = "unknown"
            else:
                p["reason"] = "defer_to_v3"
            self.assertIsNone(composition(l, p, REGISTRY), change)

    def test_no_unverified_evidence_or_unspecified_alternative(self):
        for reason in ("unverified_source", "incomplete_proof"):
            l, p = fixture(("a",))
            l.gap_history.snapshot()[1]["reason"] = reason
            self.assertIsNone(composition(l, p, REGISTRY))
        l, p = fixture(("a",))
        l.evaluated[0][1]["advisor_read_alternatives"] = [[wire("item")]]
        self.assertIsNone(composition(l, p, REGISTRY))

    def test_deletion_requires_both_receipts_and_same_candidate(self):
        joint = {"a": {"B": ("supported", [-1]), "M": ("supported", [-1, 2])}}
        states = dict(empty={}, first={}, second={}, both=joint)
        self.assertEqual(verified(states, -1, 2), ["a"])
        for key in ("empty", "first", "second"):
            self.assertEqual(verified(dict(states, **{key: joint}), -1, 2), [])
        self.assertEqual(verified(states, -1, 3), [])
        joint["a"]["M"] = ("supported", [2])
        self.assertEqual(verified(states, -1, 2), [])


class Identity(TestCase):
    def test_parameter_needs_admission_and_never_invents_name(self):
        ledger, advice = sample()
        check = advice["packet"]["check"]
        with patch("dependencies108.select_check", return_value=(None, [])):
            self.assertIsNone(parameter(ledger, advice, {}))
        with (
            patch("dependencies108.select_check", return_value=(check, [check])),
            patch("dependencies108.canonical", return_value=("Read", "{}")),
        ):
            hint = parameter(ledger, advice, {})
            self.assertEqual(hint["resource"], "deployments")
            self.assertEqual(hint["requires"], "name")
            self.assertNotIn("name", hint)

    def test_existing_or_unjustified_parameter_is_not_new(self):
        p = dict(namespace="demo", resource="units", requires="name", action=("Source", "{}"))
        a = ("Read", json.dumps(dict(resource_type="units", namespace="demo", name="new")))
        data = dict(prior=False, available=True, usable_second=True)
        result = (data, None, [], [dict(action_name="a", action_input={})] * 2, [], [])
        for known, pool, expected in ((True, [a], False), (False, [], False), (False, [a], True)):
            data["prior"] = known
            with (
                patch("identity108.registry"),
                patch("identity108.options", return_value=pool),
                patch("identity108.canonical", side_effect=[p["action"], a]),
            ):
                self.assertEqual(verify(p, result), expected)
