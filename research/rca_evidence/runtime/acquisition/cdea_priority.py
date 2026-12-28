"""CDEA-02: compare rankings of the *same* admitted checks, without changing v3.

A target is (candidate, scope, proposition). The ranker receives only state
and explicit check capabilities. No labels, model replies, or execution limits.
"""
from copy import deepcopy
from dataclasses import dataclass


@dataclass(frozen=True)
class Target:
    candidate: str
    scope: tuple
    axis: str
    role: str = "direct"
    rival: str = ""


def score(targets, state):
    """Count distinct targets per dimension. Absence of a binding is not P5."""
    dims = [set() for _ in range(5)]
    tiers = [set() for _ in range(6)]
    for target in set(targets):
        name, scope, axis = target.candidate, target.scope, target.axis
        key = name, scope, axis
        row = state.get(key)
        if not row or not scope:
            return None

        def supported(candidate, a):
            proof = state.get((candidate, scope, a), {})
            return proof.get("verdict") == "supported" and bool(proof.get("refs"))

        def grounded(candidate):
            return all(supported(candidate, a) for a in "BM")

        status, role = row["status"], target.role
        if status in ("resolved", "unavailable", "superseded", "untracked"):
            tier = 5
        elif role == "independent_conflict" and status == "conflict" and row["refs"]:
            dims[0].add(key)
            tier = 0
        elif role == "prerequisite" and status == "blocked":
            dims[4].add(key)
            tier = 4  # no inherited priority in CDEA-02
        elif role == "corroboration" and grounded(name) and status in ("open", "actionable"):
            tier = 4  # e.g. an independent capture cannot resolve a past event
        elif status != "actionable":
            return None
        elif role == "discriminator" and axis == "X":
            other = target.rival
            if not other or other == name or not (grounded(name) and grounded(other)):
                return None
            pair = (scope, frozenset((name, other)))
            dims[1].add(pair)
            tier = 1 if supported(name, "L") and supported(other, "L") else 3
            key = pair
        elif role == "direct" and axis in ("B", "M"):
            dims[2].add(key)
            tier = 1
        elif role == "direct" and axis == "L":
            dims[3].add(key)
            tier = 1 if grounded(name) else 2
        else:
            return None
        tiers[tier].add(key)
    if not any(tiers):
        return None
    return dict(five=[len(d) for d in dims], dynamic=[len(t) for t in tiers[:5]],
                level=next(i for i, t in enumerate(tiers) if t))


def _best(vectors, abstain=False):
    best = max(vectors, default=[])
    return [] if abstain and not any(best) else [i for i, v in enumerate(vectors) if v == best]


def direct_pool(snapshot, key_of, attempted):
    """Separate diagnostic pool of scoped direct obligations, never a v3 arm.

    Preserve distinct supporting records for a shared check. Reject ambiguous
    scopes and do not transfer a proposition between sources by action name.
    """
    groups = {}
    state = {(r["candidate"], tuple(r["scope"]), r["axis"]): r for r in snapshot}
    for (name, scope, axis), row in state.items():
        if row["status"] != "actionable" or axis not in ("B", "M", "L"):
            continue
        for check in row["checks"]:
            key = key_of(check)
            if key is None or key in attempted:
                continue
            item = groups.setdefault(key, dict(key=key, targets=[], checks=[]))
            item["targets"].append(Target(name, scope, axis))
            item["checks"].append(check)
    rows = []
    for item in groups.values():
        targets = item.pop("targets")
        if len({t.scope for t in targets}) != 1:
            continue
        value = score(targets, state)
        if value:
            rows.append(dict(item, targets=[vars(t) for t in targets], score=value))
    return dict(rows=rows, excluded_scopes=len(groups)-len(rows),
                **{p:_best([r["score"][p] for r in rows], True) for p in ("five","dynamic")})


def compare(pool, snapshot):
    """Return sets of best positions. A tie never uses names or input order."""
    state = {(r["candidate"], tuple(r["scope"]), r["axis"]): r for r in snapshot}
    scores = [score(item["targets"], state) for item in pool]

    base = _best([item["priority"] for item in pool])
    if not pool:
        reason = "empty"
    elif len(pool) == 1:
        reason = "single"
    elif any(s is None for s in scores):
        reason = "incomplete_binding"
    else:
        reason = "comparable"
    result = dict(reason=reason, scores=scores, v3=base, five=base, dynamic=base)
    if reason == "comparable":
        for policy in ("five", "dynamic"):
            result[policy] = _best([s[policy] for s in scores], abstain=True)
    return result


def bind(row, scope, snapshot, evaluated):
    """Require exact check provenance, not merely a matching tool name.

    A workload shortfall alone does not bind a service or establish an
    operation-level impact. Unknown competition is not a material rival.
    """
    wire = row["check"]
    direct = [Target(r["candidate"], scope, r["axis"]) for r in snapshot
              if tuple(r["scope"]) == scope and r["status"] == "actionable"
              and r["axis"] in ("B", "M", "L") and wire in r.get("checks", ())]
    if direct:
        return direct, "direct"
    if row["goals"] == ["independent_state"]:
        matches = [Target(c.identity, scope, "X", "corroboration")
                   for c, info in evaluated if info.get("candidate_source") == "observed"
                   and tuple(info.get("competition_scope_key") or ()) == scope
                   and wire in (info.get("graded_competition_next_checks") or ())]
        if matches:
            return matches, "corroboration_only"
    reason = "impact_target_unverified" if "service_impact" in row["goals"] else "no_scoped_target"
    return [], reason


class PriorityAudit:
    """Per-run side channel. Never add ranking fields to model-facing rows."""
    def __init__(self):
        self.frames = []

    def begin(self, ledger, registry):
        self.snapshot = ledger.gap_history.snapshot()
        self.frame = dict(step=ledger.entries[-1]["step"], rejected=[], pool=[])
        self.frames.append(self.frame)
        from cdea_actions import validated_arguments
        from cdea_gap_guidance import identity

        def key_of(wire):
            tool = wire["tool"]
            args = validated_arguments(tool, wire["arguments"], registry, ledger.namespace)
            return identity(tool, args) if args is not None else None

        prior = {key_of(dict(tool=e["tool"], arguments=e["args"])) for e in ledger.entries}
        self.frame["diagnostic"] = direct_pool(self.snapshot, key_of, prior)

    def reject(self, reason, wire, refs, goal):
        self.frame["rejected"].append(dict(reason=reason, check=wire, refs=sorted(refs), goal=goal))

    def capture(self, rows, scopes, ledger):
        pool = self.frame["pool"]
        for row, (key, scope) in zip(rows, scopes, strict=True):
            targets, binding = bind(row, scope, self.snapshot, ledger.evaluated)
            pool.append(dict(deepcopy(row), key=key, scope=scope, targets=targets, binding=binding))
        self.frame.update(compare(pool, self.snapshot))
        for item in pool:
            item["targets"] = [vars(t) for t in item["targets"]]
