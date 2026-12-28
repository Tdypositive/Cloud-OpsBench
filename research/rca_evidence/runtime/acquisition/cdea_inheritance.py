"""Pure CDEA-03.3 ranking over a frozen set of admitted actions for ONE scope.

Facts describe parameter availability, never positive diagnostic findings.
Only mandatory producers can borrow the priority of a blocked proposition.
"""

from dataclasses import dataclass
from collections import defaultdict

from cdea_priority import score


@dataclass(frozen=True)
class Production:
    # An action is a concrete, independently admitted read. Edges with
    # requirements are hypothetical downstream transitions, never dispatched.
    output: tuple
    inputs: frozenset = frozenset()
    action: tuple | None = None


@dataclass(frozen=True)
class Option:
    action: tuple
    direct: tuple
    inherited: int | None


def essential(routes, productions, known=()):
    """Reachability with AND inputs and OR routes, then drop each producer.

    Cycles without a reachable seed cannot create facts. If an alternative
    route survives removing an action, the action isn't indispensable.
    """
    routes = tuple(routes)
    known = frozenset(known)
    edges = tuple(productions)
    if any(path <= known for path in routes):
        return set()

    def reachable(skip):
        facts = set(known)
        while True:
            n = len(facts)
            for edge in edges:
                if edge.action is not None and (edge.action == skip or edge.inputs):
                    continue
                if edge.action is None and not edge.inputs:
                    continue
                if edge.inputs <= facts:
                    facts.add(edge.output)
            if any(path <= facts for path in routes):
                return True
            if len(facts) == n:
                return False

    if not routes or not reachable(None):
        return set()
    return {e.action for e in edges if e.action is not None and not e.inputs and not reachable(e.action)}


def freeze(scope, state, direct, routes, productions, *, attempted=(), known=(), conflict=False):
    """Build both arms once. Inputs are revalidated per native receipt.

    direct maps normalized keys to current Target objects. routes maps
    blocked targets to alternatives (sets of scoped parameter facts).
    No abstract or future query can be returned by the ranker.
    """
    if not scope or conflict or any(not part for part in scope):
        return ()
    excluded = set(attempted)
    credits = defaultdict(dict)
    live = set()
    for action, targets in direct.items():
        if action in excluded:
            continue
        for t in targets:
            key = (t.candidate, t.scope, t.axis)
            if t.scope != scope or t.role == "prerequisite" or key not in state:
                continue
            value = score([t], state)
            if not value or value["level"] >= 5:
                continue
            live.add(key)
            # A single scoped object check is one binding, even when
            # several mechanism hypotheses reference that same check.
            token = (scope, "B") if t.axis == "B" else t
            credits[action][token] = value["level"]
    edges = [
        e
        for e in productions
        if e.action not in excluded and e.output[0] == scope and all(f[0] == scope for f in e.inputs)
    ]
    inherited = {}
    for t, paths in routes.items():
        key = (t.candidate, t.scope, t.axis)
        row = state.get(key, {})
        if (
            t.scope != scope
            or key in live
            or t.role != "direct"
            or t.axis not in ("B", "M", "L")
            or row.get("status") != "blocked"
            or row.get("verdict") != "unknown"
            or row.get("refs")
            or any(f[0] != scope for path in paths for f in path)
        ):
            continue
        # Evaluate the goal's tier if its parameters became available,
        # without changing the actual state or granting evidence.
        shadow = {**state, key: dict(row, status="actionable")}
        tier = score([t], shadow)["level"]
        for action in essential(paths, edges, known):
            inherited[action] = min(inherited.get(action, 4), tier)
    return tuple(
        Option(k, tuple(sorted(credits[k].values())), inherited.get(k))
        for k in sorted(set(credits) | set(inherited))
    )


def vector(option, *, inherit):
    """Use CDEA-02 P0..P4 lexicographic counts. A shared prerequisite
    has one credit. A direct read can be promoted but never counted twice.
    """
    levels = list(option.direct)
    if option.inherited is not None:
        tier = option.inherited if inherit else 4
        if levels:
            levels[0] = min(levels[0], tier)
        else:
            levels.append(tier)
    return tuple(levels.count(i) for i in range(5))


def choose(pool, *, inherit):
    scores = {item.action: vector(item, inherit=inherit) for item in pool}
    best = max(scores.values(), default=())
    winners = [k for k, v in scores.items() if v == best and any(v)]
    return winners[0] if len(winners) == 1 else None
