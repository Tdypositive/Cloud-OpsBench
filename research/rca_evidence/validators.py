"""Normalized evidence evaluator and scoped acquisition reference implementation.

This module does not infer truth from natural language. A trusted semantic
extractor must validate predicates and their evidence bindings before admission.
No dependency on benchmark labels, golden trajectories, or raw snapshot caches.
"""
from dataclasses import dataclass
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parent

def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))

@dataclass(frozen=True)
class Observation:
    id: str
    tool: str
    scope: tuple
    text: str
    provenance: str = "unknown"
    complete: bool = False

def classify(obs):
    text = obs.text.strip().lower()
    ambiguous = ("connection failed", "no resources found", "no matching",
                 "notfound", "no error logs found", "not found", "no resources")
    if obs.provenance == "cache_miss":
        return "unavailable"
    if any(x in text for x in ambiguous):
        return ("valid" if obs.provenance in ("recorded", "derived_from_recorded")
                and obs.complete else "ambiguous")
    if not text or text.startswith(("error:", "an unexpected error", "traceback")):
        return "error"
    if obs.provenance not in ("recorded", "derived_from_recorded"):
        return "ambiguous"
    return "valid"

@dataclass(frozen=True)
class Assessment:
    predicate: str
    scope: tuple
    information: frozenset
    observation_ids: tuple
    verified: bool = False
    verdict: bool = False

def holds(bundle, assessments, scope, observations):
    return any(
        a.predicate == bundle["id"] and a.scope == scope
        and a.verified is True and a.verdict is True
        and set(bundle["requires"]) <= a.information
        and bool(a.observation_ids)
        and all(i in observations and observations[i].scope == scope
                and classify(observations[i]) == "valid"
                for i in a.observation_ids)
        for a in assessments
    )

def state(rule, assessments, scope, observations):
    assessments = tuple(assessments)
    s = any(holds(b, assessments, scope, observations) for b in rule["support"])
    r = any(holds(b, assessments, scope, observations) for b in rule["refute"])
    return "C" if s and r else "S" if s else "R" if r else "U"

def eligible(rule, assessments, scope, observations, *,
             binding_verified=False, competitor_inventory_complete=False,
             relevant_competitors=(), excluded_competitors=()):
    assessments = tuple(assessments)
    return (binding_verified is True
            and competitor_inventory_complete is True
            and set(relevant_competitors) <= set(excluded_competitors)
            and state(rule, assessments, scope, observations) == "S"
            and any(holds(b, assessments, scope, observations)
                    for b in rule["attribution"]))

def stop(eligible_conclusions, budget, feasible_checks):
    if len(set(eligible_conclusions)) == 1:
        return "Accept"
    return "Continue" if budget > 0 and feasible_checks else "Abstain"

@dataclass(frozen=True)
class Check:
    """Grounded check; requires/outputs are fully scoped hashable information keys.
    Caller must validate tool schema, argument bindings and actual availability.
    """
    key: tuple
    requires: frozenset
    outputs: frozenset

def choose_check(known, bundles, checks, executed=()):
    """One proposition at a time; caller orders review tasks before others.
    Eq. 3-5: direct check, relaxed reachability, backward dependencies,
    lexicographic score and stable input order. No predicted fact is admitted.
    """
    known = set(known)
    executed = set(executed)
    checks = [c for c in checks if c.key not in executed]
    missing = [set(b) - known for b in bundles]
    missing = [m for m in missing if m]
    ready = [c for c in checks if c.requires <= known]
    for m in missing:
        for c in ready:
            if m <= c.outputs:
                return c
    reachable = set(known)
    while True:
        nxt = reachable | set().union(*(c.outputs for c in checks
                                       if c.requires <= reachable))
        if nxt == reachable:
            break
        reachable = nxt
    targets = [m for m in missing if m <= reachable]
    if not targets:
        return None
    target = min(targets, key=len)
    dependencies = set(target)
    while True:
        nxt = dependencies | set().union(*(c.requires - known for c in checks
                      if c.outputs & dependencies and c.requires <= reachable))
        if nxt == dependencies:
            break
        dependencies = nxt
    candidates = [c for c in ready if (c.outputs - known) & dependencies]
    return max(candidates, key=lambda c: (
        len((c.outputs - known) & target),
        len((c.outputs - known) & dependencies)
    ), default=None)
