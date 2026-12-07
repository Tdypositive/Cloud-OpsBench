"""Pure ASRS decision gate for the strict runtime policy.

Inputs are outputs of scope-specific evidence validators, not raw model claims.
A positive/negative verdict must carry the IDs of admitted observations.
The gate cannot validate those observations or discover missing competitors.
"""
from dataclasses import dataclass
from enum import Enum


class Verdict(str, Enum):
    UNKNOWN = "unknown"
    SUPPORTED = "supported"
    REFUTED = "refuted"
    CONFLICT = "conflict"


@dataclass(frozen=True)
class Finding:
    positive: frozenset = frozenset()
    negative: frozenset = frozenset()
    # Incompatible source records are not necessarily logical proof of both polarities.
    source_conflicts: frozenset = frozenset()

    @property
    def verdict(self):
        if self.source_conflicts or (self.positive and self.negative):
            return Verdict.CONFLICT
        if self.positive:
            return Verdict.SUPPORTED
        if self.negative:
            return Verdict.REFUTED
        return Verdict.UNKNOWN


@dataclass(frozen=True)
class Candidate:
    identity: str
    scope: str
    binding: Finding
    mechanism: Finding
    linkage: Finding
    exclusion: Finding

    @property
    def conditions(self):
        return {"B": self.binding.verdict, "M": self.mechanism.verdict,
                "L": self.linkage.verdict, "X": self.exclusion.verdict}


def decide(candidates, *, scope, proposed, format_valid, remaining_tools,
           remaining_models, next_action=None, next_action_model_cost=0):
    """Return a conservative gate result, never mutate evidence or reorder drafts.

    next_action must be a validated, scope-relevant action selected upstream.
    Its model cost is a lower bound supplied by the caller (e.g. required review).
    No action is executed here; an unavailable action is not a negative finding.
    """
    if min(remaining_tools, remaining_models, next_action_model_cost) < 0:
        raise ValueError("Budgets and action model cost must be nonnegative")
    if not scope or any(not c.identity for c in candidates):
        raise ValueError("Scope and candidate identities must be nonempty")
    if len({(c.identity, c.scope) for c in candidates}) != len(candidates):
        raise ValueError("Duplicate candidate and scope")
    scoped = [c for c in candidates if c.scope == scope]
    conditions = {c.identity: {k: v.value for k, v in c.conditions.items()} for c in scoped}
    eligible = [c.identity for c in scoped if all(v == Verdict.SUPPORTED for v in c.conditions.values())]
    result = {"scope": scope, "proposed": proposed, "conditions": conditions,
              "eligible": eligible, "decision": "abstain", "reason": None,
              "next_action": None}
    if len(eligible) == 1 and proposed == eligible[0] and format_valid:
        return dict(result, decision="accept", reason="unique_qualified_proposal")
    if len(eligible) > 1:
        reason = "multiple_qualified_candidates"
    elif len(eligible) == 1 and proposed != eligible[0]:
        reason = "proposal_not_qualified_candidate"
    elif eligible and not format_valid:
        reason = "invalid_submission_format"
    elif any(Verdict.CONFLICT in c.conditions.values() for c in scoped):
        reason = "evidence_conflict"
    elif not scoped:
        reason = "no_candidate_in_scope"
    else:
        reason = "incomplete_or_refuted_conditions"
    result["reason"] = reason
    # Do not confuse a format/identity repair with evidence acquisition.
    if reason in {"proposal_not_qualified_candidate", "invalid_submission_format"}:
        return result
    if next_action is not None:
        if remaining_tools > 0 and remaining_models >= next_action_model_cost:
            return dict(result, decision="continue", next_action=next_action)
        result["blocked_by"] = "budget"
    else:
        result["blocked_by"] = "no_validated_action"
    return result
