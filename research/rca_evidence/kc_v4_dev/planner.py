"""Source-only planner. A read's declared outputs are possibilities, not new evidence."""
from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations
from typing import Literal

Key = tuple[str, ...]
Axis = Literal["B", "M", "L", "X", "context"]


@dataclass(frozen=True, order=True)
class Query:
    kind: str
    namespace: str
    name: str

    def wire(self):
        return {"resource_type": self.kind, "name": self.name, "namespace": self.namespace}


@dataclass(frozen=True)
class Goal:
    key: Key
    candidate: Key
    axis: Axis
    group: Key
    witness: str = ""  # different *observable signatures*, not mutually exclusive diagnoses


@dataclass(frozen=True)
class Read:
    query: Query
    needs: frozenset[Key]
    provides: frozenset[Key]
    basis: frozenset[int]
    independent: frozenset[Key] = frozenset()


@dataclass
class Snapshot:
    # Facts must be independently decoded from receipts; nothing in choose() mutates them.
    facts: dict[Key, frozenset[int]] = field(default_factory=dict)
    conflicts: dict[Key, frozenset[int]] = field(default_factory=dict)
    sources: dict[int, tuple] = field(default_factory=dict)  # same canonical observation channel is not independent
    goals: set[Goal] = field(default_factory=set)
    reads: set[Read] = field(default_factory=set)
    candidates: dict[Key, dict] = field(default_factory=dict)
    notes: set[str] = field(default_factory=set)


@dataclass(frozen=True)
class Decision:
    reason: str
    query: Query | None = None
    basis: tuple[int, ...] = ()
    score: tuple[int, ...] = ()
    proof_targets: tuple[Key, ...] = ()
    tied: tuple[Query, ...] = ()


def choose(s: Snapshot, *, attempted: set[Query], observed: set[int]) -> Decision:
    """Rank actionable frontiers of shortest nominal proofs. No budget/case/outcome input.

    All prerequisites of a producer are required. Different producers are alternatives.
    Only actual settled facts satisfy prerequisites for an immediate send. Without
    a rooted, independent way to adjudicate a conflict it stays unresolved.
    """
    known = {k for k, refs in s.facts.items() if refs and refs <= observed} - s.conflicts.keys()
    groups = {}
    for r in s.reads:
        if r.query not in attempted and r.basis and r.basis <= observed:
            groups.setdefault(r.query, []).append(r)
    # Never promise to consume the same physical query twice within a proof.
    # A producer's outputs are declared jointly possible under its prerequisites.
    # Adapter must expose one coherent declaration per canonical wire (or abstain).
    offers = [r for same in groups.values()
              if len({(x.needs,x.provides,x.independent) for x in same})==1 for r in same]

    def outputs(r):
        return {k for k in r.provides if k not in s.conflicts or
                (k in r.independent and r.basis | s.conflicts[k] <= s.sources.keys()
                 and {s.sources[i] for i in r.basis}.isdisjoint(s.sources[i] for i in s.conflicts[k]))}

    cost = dict.fromkeys(known, 0)
    while True:
        changed = False
        for r in offers:
            if r.needs <= cost.keys():
                distance = 1 + max((cost[k] for k in r.needs), default=0)
                for k in outputs(r):
                    if k not in cost or distance < cost[k]:
                        cost[k] = distance
                        changed = True
        if not changed:
            break
    credit = {}
    for g in s.goals:
        if g.key in known or g.key not in cost:
            continue
        todo, visited = [g.key], set()
        while todo:
            key = todo.pop()
            if key in visited:
                continue
            visited.add(key)
            for r in offers:
                if key not in outputs(r) or not r.needs <= cost.keys():
                    continue
                if 1 + max((cost[x] for x in r.needs), default=0) != cost[key]:
                    continue  # no cycles or speculative longer paths
                if r.needs <= known:
                    row = credit.setdefault(r.query, {"goals": set(), "direct": set(), "basis": set(), "resolves": set()})
                    row["goals"].add(g)
                    row["basis"].update(r.basis)
                    if key == g.key:
                        row["direct"].add(g)
                    if key in s.conflicts:
                        row["resolves"].add(key)
                else:
                    todo.extend(r.needs - known)
    ranked = {}
    for q, r in credit.items():
        direct = r["direct"]
        pairs = set()
        # Set-valued signatures prevent inflated comparisons of shared evidence.
        signatures = {}
        for g in direct:
            if g.witness:
                signatures.setdefault((g.group, g.candidate), set()).add(g.witness)
        for (group, a), (other_group, b) in combinations(signatures, 2):
            if group == other_group and a != b and signatures[group,a].isdisjoint(signatures[other_group,b]):
                pairs.add((group, frozenset((a,b))))
        score = (len(r["resolves"]), len(pairs),
                 len({g.key for g in direct if g.axis in ("B","M","X")}),
                 len({g.key for g in direct if g.axis == "L"}),
                 len({g.key for g in r["goals"] if g not in direct or g.axis == "context"}))
        if any(score):
            ranked[q] = score
    if not ranked:
        return Decision("yield_no_material_read")
    mx = max(ranked.values())
    tied = tuple(sorted(q for q,v in ranked.items() if v == mx))
    if len(tied) != 1:
        return Decision("yield_symmetric", score=mx, tied=tied)
    q = tied[0]
    return Decision("selected", q, tuple(sorted(credit[q]["basis"])), mx,
                    tuple(sorted({g.key for g in credit[q]["goals"]})))
