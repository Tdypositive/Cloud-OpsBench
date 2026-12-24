"""Expose one existing bound prerequisite when automatic acquisition yields.

This projects a model-directed option, never executes it or alters a verdict.
It does not infer that the prerequisite will resolve a cause. No source is
invented if the production planner, current receipt or scope cannot bind it.
"""
from cdea_actions import validated_arguments
from observation_helpers import action_key
from cdea_candidate_sets import usable_refs

def _typed_goal(check):
    caps=check.candidate_read_capabilities
    if check.role!="validator_read" or check.competition_groups or len(caps)!=1:
        return None
    cap=caps[0]; h,k=cap.candidate,cap.condition; obligation=(cap.label,cap.goal,h,k)
    if (k not in ("M","L") or cap.kind!="prerequisite_context" or not cap.predicate
            or not cap.scope or not cap.validator or not cap.basis_refs
            or set(cap.basis_refs)!=set(check.evidence_refs) or cap.goal!=frozenset({check.signature})
            or set(check.candidate_groups)!={obligation}
            or set(check.condition_groups)!={(cap.label,cap.goal,k)} or set(check.read_groups)!={(cap.label,cap.goal)}):
        return None
    return (check.signature,cap.label,cap.goal,h,k,cap.scope,cap.predicate,cap.validator)

def displayed_bindings(acquisition,view,rendered):
    """Keep only the typed obligations behind the bounded rows actually rendered."""
    import json
    if (not view or not rendered.endswith("\n"+json.dumps(view,ensure_ascii=False,sort_keys=True))
            or not hasattr(acquisition,"_plan")):
        return ()
    rows=[row for row in view.get("admitted_options",()) if row.get("role")=="validator_read"
          and row.get("minimum_batch_reads")==1]
    if not rows:
        return ()
    # Re-read the pure planner only on a displayed singleton-validator menu.
    # Do not dispatch any check or store another copy of the prompt or state.
    plan,_=acquisition._plan()
    return tuple((key,frozenset(check.evidence_refs)) for check in (plan[1] if plan else ())
                 if (key:=_typed_goal(check)) and any(
                     row.get("tool")==check.tool and row.get("arguments")==check.arguments
                     and row.get("role")==check.role and row.get("basis_refs")==list(check.evidence_refs)
                     for row in rows))

def optional_prerequisite(ledger, acquisition, decision, recent, visible_refs, previous=()):
    if (not isinstance(decision,dict) or decision.get("mode")!="yield"
            or decision.get("tier")!="observation" or decision.get("reason")!="new_bound_object_finding"
            or len(recent)!=1 or visible_refs is None or ledger.state.get("conflicts")
            or ledger.state.get("conflicting_pods")):
        return None
    ref=recent[0]["ref"]; visible=set(visible_refs) & usable_refs(ledger)
    if type(ref) is not int or ref<=0 or ref not in visible or not ledger.entries or ledger.entries[-1]["step"]!=ref:
        return None
    ws=decision.get("witnesses") or ()
    if not ws or len({w.get("candidate") for w in ws})!=len(ws):
        return None
    qs=ledger.state["Q"]; vs=ledger.state["V"]; bound=set(); scope=None; target=None
    for w in ws:
        h=w.get("candidate")
        if (w.get("ref")!=ref or w.get("condition")!="B" or w.get("verdict")!="supported"
                or not isinstance(h,str) or h not in qs or h not in vs):
            return None
        _,sep,obj=h.partition("@")
        if not sep or not obj or target not in (None,obj):
            return None
        target=obj
        q=qs[h]; ss=tuple(q.get("scope") or ()); b=q.get("conditions",{}).get("B",{})
        if (not ss or scope not in (None,ss) or b.get("verdict")!="supported"
                or ref not in b.get("positive",()) or b.get("negative") or vs[h].get("B")!="supported"
                or any(vs[h].get(k)!="unknown" for k in "MLX")):
            return None
        scope=ss;bound.add(h)
    plan,_=acquisition._plan()
    if not plan or len(plan[1])!=1:
        return None
    c=plan[1][0]; caps=c.candidate_read_capabilities
    from cdea_query_identity import contract_of,query_allowed
    contract=contract_of(ledger,acquisition.registry)
    already_attempted=(not query_allowed(ledger,c.tool,c.arguments,acquisition.registry)
        if contract is not None and contract.operation_scope(c.tool,c.arguments)
        else action_key(c.tool,c.arguments) in ledger.attempted)
    if (c.role!="validator_read" or c.competition_groups or len(caps)!=1 or set(c.evidence_refs)!={ref}
            or validated_arguments(c.tool,c.arguments,acquisition.registry,ledger.namespace) is None
            or already_attempted):
        return None
    cap=caps[0]; h,k=cap.candidate,cap.condition
    key=_typed_goal(c)
    if (key is None or h not in bound or cap.scope!=scope or vs[h].get(k)!="unknown"):
        return None
    # Same wire is not enough. A prior typed offer suppresses only this
    # same unresolved obligation, and only while its own anchors still
    # positively support the current binding. New scopes/goals stay visible.
    live_sources=visible & set(qs[h]["conditions"]["B"].get("positive",()))
    if any(old==key and sources and sources<=live_sources for old,sources in previous):
        return None
    option=dict(candidate=h,unresolved=k,prerequisite=cap.predicate,
                tool=c.tool,arguments=dict(c.arguments),basis_ref=ref,
                use="Optional prerequisite only, not evidence or a cause ranking. You may choose another native action.")
    return option,(key,frozenset(cap.basis_refs))
