"""Traceable single-question selection over a common, already validated action pool."""

from dataclasses import dataclass

@dataclass(frozen=True)
class Action:
    signature: str
    outputs: frozenset
    prerequisites: frozenset = frozenset()


def choose(slots, branches, actions, attempted, remaining, policy):
    """Single-question selection. Branches retain their support/refute direction."""
    pending = [a for a in sorted(actions, key=lambda a: a.signature) if a.signature not in attempted]
    ready = [a for a in pending if a.prerequisites <= slots and a.outputs - slots]
    if not ready or remaining < 1:
        return None
    needed = set.union(*(set(b) for _, b in branches)) - slots
    if policy == "direct_fill":
        return max(ready, key=lambda a: len(a.outputs & needed)).signature
    reached = set(slots)
    while True:
        expanded = reached.union(*(a.outputs for a in pending if a.prerequisites <= reached))
        if expanded == reached:
            break
        reached = expanded
    reachable = [(d, b) for d, b in branches if b <= reached]
    direct = lambda a: len({d for d, b in reachable if b <= slots | a.outputs})
    first = max(ready, key=direct)
    if direct(first):
        return first.signature
    if remaining == 1 or not reachable:
        return None
    _, branch = min(reachable, key=lambda db: (len(db[1] - slots), db[0], sorted(db[1])))
    closure = branch - slots
    while True:
        expanded = closure.union(*(a.prerequisites - slots for a in pending if a.prerequisites <= reached and a.outputs & closure))
        if expanded == closure:
            break
        closure = expanded
    relevant = [a for a in ready if a.outputs & closure]
    if not relevant:
        return None
    return max(relevant, key=lambda a: (len(a.outputs & (branch - slots)),
                                        len(a.outputs & closure))).signature



@dataclass(frozen=True)
class Branch:
    direction: str
    slots: frozenset
    consequence: str


@dataclass(frozen=True)
class Question:
    text: str
    branches: tuple


def expand(start, actions, *, backward=False):
    result = set(start)
    while True:
        if backward:
            new = result.union(*(a.prerequisites for a in actions if a.outputs & result))
        else:
            new = result.union(*(a.outputs for a in actions if a.prerequisites <= result))
        if result == new:
            return result
        result = new


def select(question, known, actions, attempted, remaining, strategy):
    if strategy not in ("cdea", "direct_fill"):
        raise ValueError("Unknown selection strategy")
    if len({a.signature for a in actions}) != len(actions):
        raise ValueError("Duplicate action signature")
    pending = sorted((a for a in actions if a.signature not in attempted), key=lambda a: a.signature)
    possible = expand(known, pending)
    branches = [b for b in question.branches if b.slots - known and b.slots <= possible]
    ready = [a for a in pending if a.prerequisites <= known and a.outputs - known]
    details = {
        "question": question.text, "verified_slots": sorted(known), "remaining_calls": remaining,
        "branches": [{"direction": b.direction, "missing": sorted(b.slots - known),
                      "consequence": b.consequence, "nominally_reachable": b in branches}
                     for b in question.branches],
        "pool": [{"signature": a.signature, "nominal_outputs": sorted(a.outputs),
                  "missing_prerequisites": sorted(a.prerequisites - known),
                  "already_attempted": a.signature in attempted} for a in actions],
        "selected": None, "nominal_completion": [],
    }
    if remaining <= 0 or not branches or not ready:
        details["reason"] = "budget" if remaining <= 0 else "no_open_reachable_branch"
        return details
    direct = lambda a: [b.direction for b in branches if b.slots <= known | a.outputs]
    if remaining == 1 and not any(direct(a) for a in ready):
        details["reason"] = "no_branch_can_become_ready_with_last_call"
        return details
    if strategy == "cdea":
        chosen = choose(known, [(b.direction, b.slots) for b in branches], pending, set(), remaining, "cdea")
        details["reason"] = "prioritize_branch_readiness_or_single_branch_dependencies"
    else:
        missing = set().union(*(b.slots - known for b in branches))
        reachable_actions = [a for a in pending if a.prerequisites <= possible]
        dependencies = expand(missing, reachable_actions, backward=True) - known - missing
        targets = [a for a in ready if a.outputs & missing]
        used = missing
        if not targets:
            targets = [a for a in ready if a.outputs & dependencies]
            used = dependencies
        chosen = max(targets, key=lambda a: len(a.outputs & used)).signature if targets else None
        details["reason"] = "fill_most_direct_slots_or_their_dependencies"
    if chosen is not None:
        action = next(a for a in ready if a.signature == chosen)
        details.update(selected=chosen, nominal_completion=sorted(set(direct(action))),
                       novel_nominal_slots=sorted(action.outputs - known))
    return details
