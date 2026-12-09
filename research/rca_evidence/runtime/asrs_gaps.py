"""Translate ASRS findings into diagnostic goals, not evidence or tool calls."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Gap:
    slot: str
    kind: str


def gaps(trace):
    """Keep conflict resolution separate from ordinary missing evidence.

    A refuted candidate requires reconsideration, not a search for evidence
    that forces the candidate to pass. Raw conflicts retain their own goals.
    """
    result = set()
    for issue in trace['issues']:
        if issue in {'conflicting_request_receipts', 'conflicting_admission_receipts'}:
            result.add(Gap('resolve:' + issue, 'conflict'))
    conditions = trace['conditions']
    for key, finding in conditions.items():
        if finding['verdict'] == 'conflict':
            result.add(Gap('resolve:condition:' + key, 'conflict'))
    for rival, finding in trace['competitors'].items():
        if finding['verdict'] == 'conflict':
            result.add(Gap('resolve:rival:' + rival, 'conflict'))
    if not any(f['verdict'] == 'refuted' for f in conditions.values()):
        for key in 'BML':
            if conditions[key]['verdict'] == 'unknown':
                result.add(Gap('verify:condition:' + key, 'missing'))
        if conditions['X']['verdict'] == 'unknown':
            if trace['exclusion_status'] == 'competitor_universe_not_validated':
                result.add(Gap('verify:competitor_coverage', 'coverage'))
            for rival, finding in trace['competitors'].items():
                if finding['verdict'] == 'unknown':
                    result.add(Gap('verify:rival:' + rival, 'missing'))
    return sorted(result, key=lambda gap: (gap.kind, gap.slot))


def plan(goals, known, actions, attempted, remaining, *, independent_outputs=(), strategy='cdea', required_together=False):
    """Nominal CDEA plan over a caller-validated, single-scope action pool.

    independent_outputs contains (action signature, resolution slot) pairs
    verified upstream to represent a genuinely distinct observation source.
    Ordinary outputs cannot satisfy a conflict-resolution slot. No action
    executes here; nominal slot completion is never an ASRS verdict.
    """
    from cdea import Action, Branch, Question, select

    goals = tuple(goals)
    conflicts = {g.slot for g in goals if g.kind == 'conflict'}
    targets = conflicts or {g.slot for g in goals}
    # An open gap cannot be satisfied by a stale slot from a previous state.
    known = frozenset(known) - {g.slot for g in goals}
    independent = frozenset(independent_outputs)
    filtered = [Action(a.signature, frozenset(s for s in a.outputs
                 if not s.startswith('resolve:') or (a.signature, s) in independent),
                 a.prerequisites) for a in actions]
    branches = ((Branch("all_required_reads", frozenset(targets), "re-evaluate the complete read set"),)
                if required_together and targets else tuple(
                    Branch(slot, frozenset({slot}), 're-evaluate; not an acceptance proof')
                    for slot in sorted(targets)))
    question = Question('Acquire evidence for ASRS open goals', branches)
    result = select(question, known, filtered, attempted, remaining, strategy)
    return dict(result, strategy=strategy, required_together=required_together, priority='conflict' if conflicts else 'missing_or_coverage')
