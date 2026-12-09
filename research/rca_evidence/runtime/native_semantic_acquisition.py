"""Admit displayed-source acquisition as CDEA evidence, not ASRS review.

The planner's native causal tests retain priority. When they are absent,
a complete currently admissible semantic-input batch is preferable to
speculative workload discovery. No assessment, M/L/X promotion, or stop
decision is performed here. No unobserved source path may be guessed.
"""
from dataclasses import replace
from advisor_plan import admit_read_batch


def semantic_input_choices(evaluated,ledger,registry,remaining,*,scoped_source_offers=()):
    pool={}
    refs=set()
    batches=list(scoped_source_offers)
    for candidate,info in evaluated:
        if (candidate.scope!="snapshot" or candidate.conditions["B"]!="supported"
                or any(v in {"refuted","conflict"} for v in candidate.conditions.values())):
            continue
        offers=info.get("semantic_source_checks") or []
        if offers:
            batches.append(offers)
    for offers in batches:
        current,rejected=admit_read_batch(offers,ledger,registry)
        if rejected or not current or len(current)>remaining:
            continue
        group=frozenset(current)
        for key,(check,basis) in current.items():
            existing=pool.get(key)
            groups=set(existing.read_groups) if existing else set()
            groups.add((group,group))
            anchors=set(existing.evidence_refs) if existing else set()
            anchors.update(basis)
            pool[key]=replace(check,role="semantic_comparison_input",
                read_groups=tuple(sorted(groups,key=lambda g:(sorted(g[0]),sorted(g[1])))),
                evidence_refs=tuple(sorted(anchors)))
            refs.update(anchors)
    if not pool:
        return None
    return ("Acquire displayed source for a bounded mechanism comparison; "
            "source coverage does not establish causal attribution.",
            [pool[k] for k in sorted(pool)],sorted(refs))


def prefer_semantic_inputs(planned,evaluated,ledger,registry,remaining,*,scoped_source_offers=()):
    if planned and any(c.condition_groups or c.decision_groups or c.competition_groups
                       for c in planned[1]):
        return planned
    return semantic_input_choices(evaluated,ledger,registry,remaining,scoped_source_offers=scoped_source_offers) or planned
