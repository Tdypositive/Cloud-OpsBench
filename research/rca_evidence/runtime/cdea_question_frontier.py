"""Offline cross-family comparison of already admitted CDEA read batches.

Structural priority only: specific independently observed comparison input,
scoped context, inventory alone. Not an estimate of information gain,
fault probability, future return, or root-cause sufficiency. No tool call,
label, case path, or stopping authority. The existing native policy remains
the default until paired replay and runtime validation are complete.
"""
from dataclasses import replace
from cdea import advice_decision
from cdea_actions import validated_arguments
from observation_helpers import action_key
from cdea_diagnostic_goals import (question_batches,diagnostic_question_plan,
    independently_grounded_comparison,network_only_scopes)
from asrs_code_defect import app_binding
from code_semantic_review import effect_context


def _signature(checks):
    return tuple(sorted(c.signature for c in checks))


def _valid_group(checks,ledger,registry,remaining):
    """Keep all members of a complete group, never borrow missing members."""
    if not checks:
        return False
    signatures=frozenset(c.signature for c in checks)
    if len(signatures)!=len(checks):
        return False
    observed={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
    from cdea_query_identity import contract_of,query_allowed,attempted_keys
    prior=attempted_keys(ledger,registry)
    contract=contract_of(ledger,registry)
    if contract is not None:
        active=[q for c in checks if (q:=contract.active_query(c.tool,c.arguments)) is not None]
        if len(active)!=len(set(active)):
            return False
    for c in checks:
        args=validated_arguments(c.tool,c.arguments,registry,ledger.namespace)
        if (args is None or not query_allowed(ledger,c.tool,c.arguments,registry,attempted=prior) or not c.evidence_refs
                or not set(c.evidence_refs)<=observed
                or not any(goal==signatures for _,goal in c.read_groups)):
            return False
    return True


def source_batches(ledger,registry,remaining,planned):
    """Partition the existing source pool by its declared complete AND groups."""
    if not planned or not planned[1]:
        return []
    checks=planned[1]
    if not all(c.role=="semantic_comparison_input" and c.tool in {"ListCodeFiles","GetSourceCode"}
               and not (c.condition_groups or c.competition_groups or c.decision_groups) for c in checks):
        return []
    by_signature={c.signature:c for c in checks}
    groups={goal for c in checks for _,goal in c.read_groups}
    rows=[]
    deferred=network_only_scopes(ledger)
    for goal in sorted(groups,key=lambda g:tuple(sorted(g))):
        if not goal or not goal<=by_signature.keys():
            continue
        batch=[replace(by_signature[k],read_groups=((goal,goal),)) for k in sorted(goal)]
        apps={c.arguments.get("app_name") for c in batch}
        if len(apps)!=1 or not isinstance(next(iter(apps)),str) or not _valid_group(batch,ledger,registry,remaining):
            continue
        app=next(iter(apps))
        bound=app_binding(ledger,app)[0].verdict
        effect=effect_context(ledger,app)
        if bound in {"refuted","conflict"} or effect["status"] in {"conflicting_effect_observations","effect_context_limit"}:
            continue
        typed=bound=="supported" and independently_grounded_comparison(ledger,app)
        scoped=bound=="supported" and any(e.get("effect_eligible") for e in effect["effects"])
        # A co-observed generic network symptom does not establish local
        # application mechanism specificity. Do not apply this to unrelated
        # apps, independently grounded comparisons or native model actions.
        tier=2 if typed else 1 if scoped and app not in deferred else 0
        plan=(planned[0],batch,sorted({r for c in batch for r in c.evidence_refs}))
        rows.append({"goal":"source_mechanism_comparison","target":app,"tier":tier,
                     "nominal_reads":len(batch),"signature":_signature(batch),"plan":plan,
                     "basis":"typed_local_effect_or_resource_contrast" if typed else
                       "scoped_positive_effect" if tier else "inventory_or_nonspecific_context"})
    return rows


def compare(ledger,registry,remaining,planned):
    """Return a shadow comparison with the actual existing selection.

    Preserve typed native obligations and discovery fallbacks. All optional
    contextual families share the same tier; the tier is not a family weight.
    Retain the existing selection on ties. No source-only fallback is removed when another batch is absent.
    """
    old_question=diagnostic_question_plan(ledger,registry,remaining,planned)
    old_plan=old_question[1] if old_question else planned
    if not old_plan:
        return {"status":"no_plan","changed":False,"rows":[],"selected":None,"legacy":None}
    def selected(plan):
        return advice_decision(plan[0],plan[1],remaining,"cdea",contrast_ledger=ledger)["selected"]
    legacy=selected(old_plan)
    if planned and any(c.condition_groups or c.decision_groups or c.competition_groups for c in planned[1]):
        return {"status":"preserve_typed_native_obligation","changed":False,"rows":[],
                "selected":legacy,"legacy":legacy}
    rows=source_batches(ledger,registry,remaining,planned)
    for q in question_batches(ledger,registry,remaining):
        checks=q["plan"][1]
        if _valid_group(checks,ledger,registry,remaining):
            rows.append({"goal":q["goal"],"target":None,"tier":1,
                "nominal_reads":len(checks),"signature":_signature(checks),
                "plan":q["plan"],"basis":"observed_scope_or_incident_context"})
    for r in rows:
        r["first_action"]=selected(r["plan"])
    rows=[r for r in rows if r["first_action"] is not None]
    legacy_rows=[r for r in rows if legacy in r["signature"]]
    # Do not invent a comparison when an existing plan cannot be represented
    # as a complete admitted group (e.g. pure discovery).
    if not rows or not legacy_rows:
        return {"status":"preserve_unrepresented_plan","changed":False,"rows":[],
                "selected":legacy,"legacy":legacy}
    rank=lambda r:r["tier"]
    best=max(map(rank,rows))
    winners=[r for r in rows if rank(r)==best]
    winner=next((r for r in winners if legacy in r["signature"]),None)
    if winner is None:
        winner=min(winners,key=lambda r:r["signature"])
    action=legacy if legacy in winner["signature"] else winner["first_action"]
    return {"status":"compared","scope":"structural_opportunity_not_verified_discrimination",
        "legacy":legacy,"selected":action,"changed":action!=legacy,
        "selected_goal":winner["goal"],
        "rows":[{k:v for k,v in r.items() if k!="plan"} for r in rows]}
