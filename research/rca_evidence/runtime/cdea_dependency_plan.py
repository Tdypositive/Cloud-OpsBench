"""CDEA conditional dependency planning for unresolved scoped observations.

The graph models acquisition opportunities, not causal truth. A predicted
identity or channel output is conditional on a valid future observation.
Only a concrete currently admitted first action may execute. Rebuild the
graph after each receipt; do not assume a predicted output was obtained.
No case labels, benchmark answers, submitted candidates or stopping gates.
"""
from cdea import Action, Branch, Question, select
from cdea_actions import validated_arguments, select_check
from observation_helpers import action_key


def dependency_plan(ledger, registry, remaining, *, proactive=False, target_app=None):
    from asrs_performance import performance_context
    from asrs_code_defect import app_binding
    from asrs_scheduling import observed_rows
    from performance_code_scope import listed_paths
    from code_semantic_review import effect_context
    from cdea_observation_goals import resource_comparison_goals
    from cdea_diagnostic_goals import network_only_scopes

    empty={"scope":"conditional_observation_channel_plan_not_causal_proof",
           "decision":None,"wire":None,"basis_refs":[],"deferred_actions":0,"comparison_goal":None}
    if remaining<=0:
        return empty
    context=performance_context(ledger,observable=True)
    # Names are taken only from validated actual observations, never case
    # metadata, fault labels or guessed future resource identifiers.
    goals=resource_comparison_goals(ledger)
    anchors={app:set().union(*map(set,dimensions.values())) for app,dimensions in goals.items()}
    network_limited=network_only_scopes(ledger)
    empty["deferred_network_only_scopes"]=sorted(network_limited)
    broad_scope=set()
    if not proactive and not context["source_conflicts"] and context["source_ref"] is not None:
        for row in context["rows"]:
            if (row["target"].startswith("app/") and row["target"][4:] not in network_limited
                    and set(row["categories"])-{"unclassified"}):
                anchors.setdefault(row["target"][4:],set()).add(context["source_ref"])
                broad_scope.add(row["target"][4:])
    for e,raw in observed_rows(ledger):
        app=e["args"].get("app_name")
        if not proactive and e["tool"]=="ListCodeFiles" and app not in network_limited and listed_paths(raw,app):
            if effect_context(ledger,app)["status"]=="positive_scoped_effect":
                anchors.setdefault(app,set()).add(e["step"])
                broad_scope.add(app)
    observed={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
    attempted=set()
    for e in ledger.entries:
        args=validated_arguments(e["tool"],e["args"],registry,ledger.namespace)
        if args is not None:
            attempted.add(action_key(e["tool"],args))
    known=set()
    actions={}
    branches=[]
    specific=[]
    wires={}
    # Each channel is an acquisition input for comparison, not a certificate
    # for a named fault. Logs are alternative inputs to one channel, not
    # multiple independent causal witnesses. Already attempted channels are
    # not retried, including unavailable returns.
    for app,refs in sorted(anchors.items()):
        if target_app is not None and app!=target_app:
            continue
        refs=refs & observed
        if not refs:
            continue
        binding,_=app_binding(ledger,app)
        if binding.verdict in {"refuted","conflict"}:
            continue
        anchor_slot="scope_observed:"+app
        bound_slot="identity_validated:"+app
        known.add(anchor_slot)
        if binding.verdict=="supported" and set(binding.positive)<=observed:
            known.add(bound_slot)
        def register(tool,args,outputs,requires,bases):
            canonical=validated_arguments(tool,args,registry,ledger.namespace)
            if canonical is None:
                return
            sig=action_key(tool,canonical)
            if sig in attempted:
                return
            # A concrete scope must be grounded now, even if the independent
            # identity check is still a future prerequisite of this action.
            for ref in sorted(bases):
                offer={"tool":tool,"arguments":args,"basis":ref,
                    "supports":"The scoped return supplies a distinct observation input for comparison.",
                    "challenges":"An unavailable or inconclusive return leaves the comparison unresolved."}
                _,allowed=select_check([offer],ledger,registry)
                if allowed:
                    actions[sig]=Action(sig,frozenset(outputs),frozenset(requires))
                    wires[sig]=({"tool":tool,"arguments":canonical},[ref])
                    return
        manifest={"app_name":app}
        desc={"namespace":ledger.namespace,"resource_type":"deployments","name":app}
        if bound_slot not in known:
            register("GetAppYAML",manifest,{bound_slot},{anchor_slot},refs)
            register("DescribeResource",desc,{bound_slot},{anchor_slot},refs)
        channels=(
            ("workload_configuration",(("GetAppYAML",manifest),)),
            ("runtime_logs",(("GetErrorLogs",{"namespace":ledger.namespace,"service_name":app}),
                              ("GetRecentLogs",{"namespace":ledger.namespace,"service_name":app}))),
            ("dependency_topology",(("GetServiceDependencies",{"service_name":app}),)),
        )
        if proactive or app not in broad_scope:
            # Early acquisition requires a typed observed resource signal
            # and a specific complementary input, not any alert or any
            # unattempted tool. Keep broad channel exploration stall-only.
            channels=channels[:1]
        for channel,alternatives in channels:
            # Treat a prior attempt at any alternative as exhausted for this
            # conservative recovery policy, not as proof of normality.
            signatures={action_key(tool,args) for tool,wire in alternatives
                        if (args:=validated_arguments(tool,wire,registry,ledger.namespace)) is not None}
            if not signatures or signatures & attempted:
                continue
            slot="comparison_input:"+app+":"+channel
            for tool,args in alternatives:
                # The identity-establishing manifest can also provide
                # configuration context; do not charge the same action twice.
                canonical=validated_arguments(tool,args,registry,ledger.namespace)
                sig=action_key(tool,canonical) if canonical is not None else None
                if sig in actions:
                    previous=actions[sig]
                    actions[sig]=Action(sig,previous.outputs|{slot},previous.prerequisites)
                else:
                    register(tool,args,{slot},{anchor_slot,bound_slot},refs|set(binding.positive))
            # A resource goal is counted once per distinct measured dimension,
            # never once per alert, receipt, candidate or repeated tool.
            # The shared manifest can cover several nominal comparisons.
            dimensions=goals.get(app,{}) if channel=="workload_configuration" else {}
            if dimensions:
                for dimension in dimensions:
                    branch=Branch(slot+":"+dimension,frozenset({bound_slot,slot}),
                                  "Obtain displayed "+dimension+" configuration to contextualize the observed effect.")
                    branches.append(branch)
                    specific.append(branch)
            else:
                branches.append(Branch(slot,frozenset({bound_slot,slot}),
                                       "Acquire an independent scoped comparison input; validate actual return."))
    if not actions or not branches:
        return empty
    # Prefer feasible observation-linked contrast goals over broad channel
    # discovery. This is a structural priority, not empirical information gain.
    # If the specific path is infeasible, keep the original recovery options.
    decision=None
    if specific:
        decision=select(Question("Acquire complementary observed-resource comparison inputs",tuple(specific)),
                        known,list(actions.values()),set(),remaining,"cdea")
    if decision is not None and decision["selected"] is not None:
        priority="observed_dimension_comparison"
    else:
        decision=select(Question("Acquire unresolved scoped observation channels",tuple(branches)),
                        known,list(actions.values()),set(),remaining,"cdea")
        priority="ordinary_scoped_channel"
    decision["goal_priority"]=priority
    chosen=decision["selected"]
    if chosen is not None and not actions[chosen].prerequisites<=known:
        raise RuntimeError("Conditional action was selected before prerequisites")
    wire,basis=wires[chosen] if chosen is not None else (None,[])
    goal=None
    if wire is not None:
        app=wire["arguments"].get("app_name") or wire["arguments"].get("service_name") or wire["arguments"].get("name")
        if wire["tool"]=="GetAppYAML" and app in goals:
            goal={"app":app,"complementary_channel":"workload_configuration",
                  "observed_resource_dimensions":goals[app],
                  "scope":"comparison_opportunity_not_validated_mechanism"}
    return dict(empty,decision=decision,wire=wire,basis_refs=basis,comparison_goal=goal,
                deferred_actions=sum(not a.prerequisites<=known for a in actions.values()))
