"""Offline design reference only. No tool calls, scoring, model or Submit hook.

Inputs describe one scoped proposal after evidence validation. Callers must
check provenance, draft freshness, format, scope and the full candidate set.
Only include new, feasible, decision-relevant checks (including prerequisites).
"""
from dataclasses import dataclass
from enum import Enum

from asrs_decision import Candidate, Verdict


class Competition(Enum):
    UNASSESSED = "unassessed"
    NO_MATERIAL_RIVAL = "no_material_rival_in_checked_scope"
    OPEN = "material_rival_unresolved"


@dataclass(frozen=True)
class Context:
    lead: Candidate
    competition: Competition
    # A witnessed path to the affected operation, weaker than causal L.
    path_refs: frozenset[int] = frozenset()
    # Exhaustion needs an independent coverage audit, not an empty action list.
    remaining_evidence_unreachable: bool = False
    checks: frozenset[str] = frozenset()
    material_conflict: bool = False


def actionable_gaps(ctx):
    """Shared evidence view. Empty means CDEA yields, not that ASRS accepts."""
    goals = set(ctx.checks)
    if not goals <= {"B", "M", "L", "X", "conflict", "dependency"}:
        raise ValueError("unknown goal")
    if ctx.competition is not Competition.OPEN:
        goals.discard("X")
    return frozenset(goals)


def submission(ctx):
    """ASRS only. Assumes a fresh, well-formed proposal. No check selection."""
    v = ctx.lead.conditions
    if Verdict.REFUTED in v.values():
        return "revise"
    if actionable_gaps(ctx):
        return "investigate"
    if (ctx.material_conflict or Verdict.CONFLICT in v.values()
            or ctx.competition is not Competition.NO_MATERIAL_RIVAL):
        return "unresolved"
    if not all(v[k] == Verdict.SUPPORTED for k in "BM"):
        return "unresolved"
    if v["L"] == Verdict.SUPPORTED:
        return "strict" if v["X"] == Verdict.SUPPORTED else "local"
    if (ctx.path_refs and all(type(r) is int and r > 0 for r in ctx.path_refs)
            and ctx.remaining_evidence_unreachable is True):
        return "limited"
    return "unresolved"
