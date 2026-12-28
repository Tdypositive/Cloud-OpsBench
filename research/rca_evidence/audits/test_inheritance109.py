from copy import deepcopy
from itertools import permutations
from types import SimpleNamespace as NS
from unittest import TestCase

from cdea_inheritance import Production, choose, essential, freeze, vector
from cdea_priority import Target
from inheritance109 import chronological, requirements

S = ("entity", "operation")
OTHER = ("another", "operation")
P = ("first", "{}")
D = ("direct", "{}")
Q = ("second", "{}")
F = (S, 1, "ns", "type", "name")
G = (S, 1, "ns", "next", "name")
H = (S, 2, "ns", "other", "name")


def goal(axis, name="hypothesis", scope=S):
    return Target(name, scope, axis)


def state(axis, status, name="hypothesis", scope=S):
    return {(name, scope, axis): dict(status=status, verdict="unknown", refs=[])}


def pair():
    return dict(
        scope=S,
        state=state("M", "blocked") | state("L", "actionable"),
        direct={D: [goal("L")]},
        routes={goal("M"): [{F}]},
        productions=[Production(F, action=P)],
    )


class Inheritance(TestCase):
    def test_positive_control_same_candidates(self):
        data = pair()
        copy = deepcopy(data)
        pool = freeze(**data)
        self.assertEqual({x.action for x in pool}, {P, D})
        for order in permutations(pool):
            self.assertEqual(choose(order, inherit=False), D)
            self.assertEqual(choose(order, inherit=True), P)
        self.assertEqual(data, copy)

    def test_shared_predecessor_uses_highest_tier_once(self):
        data = pair()
        data["state"].update(state("L", "blocked", "rival"))
        data["routes"][goal("L", "rival")] = [{F}]
        data["productions"] *= 2
        pre = next(x for x in freeze(**data) if x.action == P)
        self.assertEqual(vector(pre, inherit=False), (0, 0, 0, 0, 1))
        self.assertEqual(vector(pre, inherit=True), (0, 1, 0, 0, 0))

    def test_direct_and_prerequisite_same_read(self):
        data = pair()
        for name in ("a", "b", "c"):
            data["state"].update(state("B", "actionable", name))
            data["direct"].setdefault(P, []).append(goal("B", name))
        pool = freeze(**data)
        self.assertEqual(len(pool), 2)
        pre = next(x for x in pool if x.action == P)
        for flag in (False, True):
            self.assertEqual(vector(pre, inherit=flag), (0, 1, 0, 0, 0))

    def test_equal_tiers_abstain(self):
        data = pair()
        data["state"].update(state("B", "actionable"))
        data["direct"] = {D: [goal("B")]}
        pool = freeze(**data)
        self.assertEqual(choose(pool, inherit=False), D)
        self.assertIsNone(choose(pool, inherit=True))
        self.assertIsNone(choose((), inherit=True))

    def test_only_reachable_first_action(self):
        data = pair()
        data["routes"][goal("M")] = [{H}]
        data["productions"].extend([Production(G, frozenset({F})), Production(H, frozenset({G}))])
        self.assertEqual(choose(freeze(**data), inherit=True), P)
        self.assertEqual(choose(freeze(**data, attempted=[P]), inherit=True), D)

    def test_cycle_unseeded_or_unreachable(self):
        edges = [Production(F, frozenset({G})), Production(G, frozenset({F}))]
        self.assertFalse(essential([{G}], edges))
        edges.append(Production(F, action=P))
        self.assertEqual(essential([{G}], edges), {P})
        self.assertFalse(essential([{G, H}], edges))
        self.assertFalse(essential([{G}], [Production(G, frozenset({F}), action=Q)], known={F}))

    def test_substitute_and_conjunctive_requirements(self):
        edges = [Production(F, action=P), Production(G, action=Q)]
        self.assertEqual(essential([{G, F}], edges), {P, Q})
        self.assertFalse(essential([{F}, {G}], edges))
        self.assertFalse(essential([{G}], edges + [Production(G, action=P)]))
        self.assertFalse(essential([{G}], edges, known={G}))
        self.assertFalse(essential([{G}, set()], edges))

    def test_direct_path_target_change_and_conflict(self):
        data = pair()
        for status in (
            "resolved",
            "superseded",
            "unavailable",
            "open",
            "untracked",
            "conflict",
            "actionable",
        ):
            data["state"].update(state("M", status))
            self.assertEqual([x.action for x in freeze(**data)], [D])
        self.assertFalse(freeze(**pair(), conflict=True))
        self.assertEqual([x.action for x in freeze(**pair(), known={F})], [D])

    def test_scope_and_provenance(self):
        for f in ((OTHER, *F[1:]), (S, 2, *F[2:]), (S, 1, "outside", "type", "name")):
            data = pair()
            data["productions"] = [Production(f, action=P)]
            self.assertEqual([x.action for x in freeze(**data)], [D])

    def test_no_order_id_or_remaining_budget_effect(self):
        for remaining in (0, 1, 10000):
            data = pair()
            for row in data["state"].values():
                row.update(remaining=remaining)
            for first in ("a", "z"):
                data["productions"] = [Production(F, action=(first, "{}"))]
                self.assertEqual(choose(freeze(**data), inherit=True), (first, "{}"))

    def test_chronological_copy_does_not_expose_future(self):
        l = NS(
            entries=[dict(step=i) for i in (1, 3, -3, 6)],
            steps=[],
            namespace="ns",
            evaluated=[],
            state={},
            raw=lambda i: i,
            facts=lambda k: [(-3, "value")],
        )
        v, ids = chronological(l)
        self.assertEqual(ids, {1: 1, 3: 2, -3: 3, 6: 4})
        self.assertEqual(v.raw(3), -3)
        self.assertEqual(v.facts("field"), [(3, "value")])
        self.assertEqual(l.entries[2]["step"], -3)

    def test_require_real_blocked_wire_and_valid_source(self):
        req = dict(tool="Inspect", fields=["name"], basis=1)
        row = dict(status="blocked", axis="M", scope=S, candidate="hypothesis", requires=[req])
        w = dict(tool="Inspect", basis=1, arguments={"resource_type": "type"})
        info = dict(candidate_source="observed", competition_scope_key=S, next_checks=[w])
        l = NS(namespace="ns", evaluated=[(NS(identity=row["candidate"]), info)])
        self.assertEqual(requirements(l, [row], {1}), {goal("M"): (frozenset({F}),)})
        self.assertFalse(requirements(l, [row], set()))
        self.assertFalse(requirements(l, [dict(row, status="open")], {1}))
        info["next_checks"].append(dict(w, arguments=dict(resource_type="other")))
        self.assertFalse(requirements(l, [row], {1}))


class Adapter(TestCase):
    def test_unknown_or_ambiguous_source_cannot_borrow_a_scope(self):
        from inheritance109 import producer

        hint = dict(action=P, namespace="ns", resource="type", requires="name")
        self.assertIsNone(producer(hint, 1, (), {}))
        paths = {goal("M"): [{F}]}
        self.assertIsNone(producer(hint, 2, (), paths))
        self.assertIsNone(producer(hint, 1, [OTHER], paths))
        self.assertEqual(producer(hint, 1, (), paths), Production(F, action=P))
        paths[goal("M", scope=OTHER)] = [{(OTHER, *F[1:])}]
        self.assertIsNone(producer(hint, 1, (), paths))

    def test_end_to_end_observed_owner_blocks_named_query(self):
        from pydantic import BaseModel
        from test_forecast103 import sample
        from inheritance109 import inspect_position

        class Args(BaseModel):
            namespace: str
            resource_type: str
            name: str

        ledger, advice = sample()
        wire = advice["packet"]["check"]
        wire.update(supports="Identity is confirmed", challenges="Identity does not match")
        ledger.steps = [NS(action_input=ledger.entries[0]["args"], observation=ledger.raw(1))]
        ledger.actions = [dict(delta=dict(kind="fresh"))]
        ledger.priority_audit = NS(frame=dict(step=1, pool=[]))
        missing = dict(wire, arguments=dict(namespace=ledger.namespace, resource_type="deployment"))
        info = dict(
            candidate_source="observed",
            competition_scope_key=S,
            next_checks=[missing],
            advisor_read_batch=[wire],
        )
        ledger.evaluated = [(NS(identity="x", conditions={"M": "unknown"}), info)]
        link = dict(wire, tool="Inspect", arguments=dict(wire["arguments"]))
        rows = [
            dict(
                candidate="x",
                scope=S,
                axis="M",
                status="blocked",
                verdict="unknown",
                refs=[],
                requires=[dict(tool="DescribeResource", basis=1, fields=["name"])],
            ),
            dict(
                candidate="x",
                scope=S,
                axis="L",
                status="actionable",
                verdict="unknown",
                checks=[link],
                refs=[],
            ),
        ]
        ledger.gap_history = NS(snapshot=lambda: rows)
        acc = NS(
            ledger=ledger,
            registry={k: NS(args_schema=Args) for k in ("DescribeResource", "Inspect")},
            records=[dict(reason="no_admissible_check", frontier=[], packet=None, request=2)],
        )
        result = inspect_position(acc, NS(step_id=1))
        self.assertEqual(result["new_candidates"], 1)
        self.assertEqual(result["eligible_comparable"], 1)
        self.assertEqual(result["eligible_changed"], 1)
        # A stale producer cannot retain priority after the target is resolved.
        rows[0].update(status="resolved", verdict="supported", refs=[1])
        self.assertFalse(inspect_position(acc, NS(step_id=1))["inherited"])
