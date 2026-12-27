"""Offline prototype. No case identifier, failure class, label, submit hook or tool executor."""
from dataclasses import dataclass
from fractions import Fraction
import re

from observation_helpers import RESOURCE_NAME, response_status


@dataclass(frozen=True)
class Fact:
    scope: tuple  # namespace, object identity, applicable time/window
    unit: str
    value: object
    ref: int


def compare(scope, unit, left, relation, right):
    """Compare already typed, complete facts. A mismatch is not a causal verdict."""
    if relation not in {"at_least", "at_most", "member", "covers"}:
        raise ValueError("Unsupported relation")
    if not scope or not unit or any(x is None or x == "" for x in scope):
        return "unknown"
    sides = []
    for source in (left, right):
        values = set()
        for f in source:
            if f.scope != scope or f.unit != unit or type(f.ref) is not int or f.ref <= 0:
                continue
            if type(f.value) not in (int, str, frozenset):
                return "unknown"
            values.add(f.value)
        if len(values) > 1:
            return "conflict"
        sides.append(next(iter(values), None))
    a, b = sides
    if a is None or b is None:
        return "unknown"
    if (relation == "member" and type(a) in (int, str) and isinstance(b, frozenset)
            and all(type(x) is type(a) for x in b)):
        ok = a in b
    elif relation == "covers" and isinstance(a, frozenset) and isinstance(b, frozenset):
        ok = a >= b
    elif relation in {"at_least", "at_most"} and type(a) is int and type(b) is int:
        ok = a >= b if relation == "at_least" else a <= b
    else:
        return "unknown"
    return "met" if ok else "unmet"


def tokens(text):
    return set(re.findall(r"[\w.-]+", text or ""))


def usable(step):
    return (step.get("action_type") == "tool" and not step.get("error")
            and response_status(step.get("observation")) == "observed")


def inventory(step, ns, normalize):
    """Adapter for named inventory rows. Never infer the absence of other rows."""
    args = step["action_input"] or {}
    if (step["action_name"] != "GetResources" or not usable(step) or args.get("namespace") != ns
            or args.get("name") or args.get("label_selector") or args.get("output_yaml")):
        return None
    kind = normalize(args.get("resource_type"))
    lines = [r.split() for r in step["observation"].splitlines() if r.strip()]
    if not lines or not lines[0] or lines[0][0] != "NAME" or len(lines) < 2:
        return None
    column = lines[0].index("READY") if "READY" in lines[0] else None
    if kind != "services" and column is None:
        return None
    if not kind:
        return None
    results = {}
    for row in lines[1:]:
        if not re.fullmatch(RESOURCE_NAME, row[0]) or row[0] in results:
            return None
        state = "unknown"
        if column is not None:
            if len(row) <= column or not re.fullmatch(r"[0-9]{1,9}/[0-9]{1,9}", row[column]):
                return None
            ready, expected = map(int, row[column].split("/"))
            scope = (ns, kind, row[0], step["step_id"])
            state = compare(scope, "count", [Fact(scope, "count", ready, step["step_id"])],
                            "at_least", [Fact(scope, "count", expected, step["step_id"])])
        results[row[0]] = state
    return kind, results


def priority(states, mentions):
    """All arms receive the same candidates and fields. Return sets, not lexical winners."""
    all_names = frozenset(states)
    deficit = frozenset(n for n in all_names if states[n] == "unmet")
    overlap = all_names.intersection(mentions)
    return dict(uniform=all_names, deficit=deficit or all_names, shortage_only=deficit,
                attention=overlap or all_names, selective=deficit or overlap)


def expected(group, hits):
    # Uniform within ties, without label-informed tie breaking.
    return Fraction(len(group.intersection(hits)), len(group)) if group else Fraction(0)
