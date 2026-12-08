"""Reusable deterministic evidence predicates over normalized values.

These are arithmetic/set relations, not causal or scope validation.
Callers remain responsible for identity, units, time, and receipt checks.
"""
from decimal import Decimal, InvalidOperation


def nonnegative(value):
    if not isinstance(value, (Decimal, int, str)) or isinstance(value, bool):
        return None
    try:
        number = Decimal(value)
    except (InvalidOperation, TypeError, ValueError):
        return None
    return number if number.is_finite() and number >= 0 else None


def exceeds_all_bounds(request, bounds, *, used=0):
    """Explicit nonempty domain; every displayed bound must be violated.

    The used term supports quota arithmetic. Default zero gives the
    absolute capacity inequality. Units must already be normalized.
    """
    requested, consumed = nonnegative(request), nonnegative(used)
    limits = tuple(nonnegative(bound) for bound in bounds)
    if (requested is None or requested == 0 or consumed is None
            or not limits or any(bound is None for bound in limits)):
        return False
    try:
        total = requested if consumed == 0 else consumed + requested
        return all(total > bound for bound in limits)
    except ArithmeticError:
        return False


def complete_partition(domain, *parts):
    """Nonvacuous, disjoint, exhaustive partition of a DECLARED domain."""
    domain = frozenset(domain)
    covered = set()
    for part in parts:
        values = frozenset(part)
        if covered & values:
            return False
        covered.update(values)
    return bool(domain) and covered == domain
