"""Candidate-specific tie-break on already admitted, equally ranked actions."""

def obligations(check,pool,remaining):
    by_sig={c.signature:c for c in pool}
    result=set()
    for label,goal,h,k in getattr(check,"candidate_groups",()):
        item=(label,goal,h,k)
        if (check.signature in goal and goal<=by_sig.keys()
                and all(item in getattr(by_sig[s],"candidate_groups",())
                    and (label,goal) in by_sig[s].read_groups
                    and (label,goal,k) in by_sig[s].condition_groups for s in goal)):
            result.add((h,k))
    return sorted(result)


def profile(check,pool,remaining,values):
    best=0
    for h,k in obligations(check,pool,remaining):
        v=values.get(h,{})
        if v.get(k)!="unknown" or any(v.get(j) in ("conflict","refuted") for j in "BML"):
            continue
        if k in "ML" and v.get("B")=="supported":
            other="L" if k=="M" else "M"
            best=max(best,2 if v.get(other)=="supported" else 1)
    return best


def choose(checks,decision,remaining,values):
    old=decision.get("selected")
    quality=decision.get("quality_priority",{})
    joint=decision.get("joint_priority",{})
    if (not old or quality.get("status")!="evaluated"
            or decision.get("policy_comparison",{}).get("search_limited")
            or decision.get("contrast_priority",{}).get("changed")
            or (joint and joint.get("status")!="evaluated")):
        return None
    q=quality["scores"]
    j=joint.get("scores",{})
    distances={p["signature"]:p["calls"] for p in decision["nominal_plans"] if not p["search_limited"]}
    if old not in q or old not in distances or distances[old] is None:
        return None
    eligible=[c for c in checks if c.signature in q and q[c.signature]==q[old]
              and (not joint or (c.signature in j and old in j and j[c.signature]==j[old]))
              and distances.get(c.signature) is not None]
    ranks={c.signature:profile(c,checks,remaining,values) for c in eligible}
    if old not in ranks or max(ranks.values(),default=0)<=ranks[old]:
        return None
    selected=min(s for s,v in ranks.items() if v==max(ranks.values()))
    return dict(previous=old,selected=selected,profiles=ranks,
                scope="current_bound_candidate_nominal_test_not_predicted_success")


def apply(checks,decision,remaining,values):
    pref=choose(checks,decision,remaining,values)
    if pref is None:
        return decision
    selected=pref["selected"]
    selected_check=next(c for c in checks if c.signature==selected)
    direct=sorted({repr(sorted(batch)) for batch,goal in selected_check.read_groups if goal=={selected}})
    comparison=dict(decision["policy_comparison"])
    distance=next(p["calls"] for p in decision["nominal_plans"] if p["signature"]==selected)
    comparison.update(cdea=selected,cdea_nominal_calls=distance,status="same" if selected==comparison["direct_fill"] else "different")
    return dict(decision,selected=selected,nominal_calls_to_branch=distance,nominal_completion=direct,novel_nominal_slots=[selected],
                candidate_value_priority=pref,policy_comparison=comparison,
                reason="prefer_current_bound_candidate_key_gap_on_equal_nominal_rank")


def live_pairs(state):
    """Comparison axes are not claims of mutual exclusion."""
    values=state["V"]
    pairs=set()
    for row in state.get("semantic",{}).get("claim_comparisons",[]):
        a,b=row["candidates"]
        if all(values.get(h,{}).get("B")=="supported"
               and not any(values[h].get(k) in ("refuted","conflict") for k in "BML")
               for h in (a,b)):
            pairs.add(tuple(sorted((a,b))))
    return sorted(pairs)


def pair_targets(check,pool,remaining,state):
    """Only independently declared, complete M/L tests for a live pair.

    A targeted read is a possible comparison input, not a forecast that
    the returned observation distinguishes the candidates.
    """
    targets={(h,k) for h,k in obligations(check,pool,remaining)
             if k in "ML" and state["V"].get(h,{}).get(k)=="unknown"}
    return [dict(candidates=list(pair),obligations=[dict(candidate=h,condition=k)
                     for h,k in sorted(targets) if h in pair])
            for pair in live_pairs(state) if any(h in pair for h,k in targets)]


def nway_tests(check,pool,remaining,candidate_sets):
    """Require explicit direct, complete validator capabilities, not bare M/L tags.

    A concentration on some members can clarify only those conditions.
    Repeating a measurement for every member, ordinary coverage, aggregate
    co-observation and unavailable data create no distinguishing priority.
    Multiple possible batches are separate alternatives, never summed.
    """
    from cdea_placement_controls import matching_capacity_controls
    by_sig={c.signature:c for c in pool}
    batches={}
    for cap in getattr(check,"candidate_read_capabilities",()):
        label,goal,candidate,axis=cap.label,cap.goal,cap.candidate,cap.condition
        item=(label,goal,candidate,axis)
        if (cap.kind!="direct_discriminator" or axis not in ("M","L")
                or not cap.predicate or not cap.validator or not cap.basis_refs
                or check.signature not in goal
                or not goal<=by_sig.keys()
                or not all(cap in getattr(by_sig[s],"candidate_read_capabilities",())
                    and item in getattr(by_sig[s],"candidate_groups",())
                    and (label,goal) in by_sig[s].read_groups
                    and (label,goal,axis) in by_sig[s].condition_groups for s in goal)
                or not set(cap.basis_refs)<=set().union(*(by_sig[s].evidence_refs for s in goal))):
            continue
        batches.setdefault((cap.scope,goal),set()).add(cap)
    tests=[]
    for group in candidate_sets.get("sets",[]):
        if group.get("kind")!="bound_local":
            continue
        active={x["candidate"]:x for x in group["members"] if x["status"] in ("open","locally_qualified")}
        if not active:
            continue
        # A candidate already refuted locally is not a read target. It can
        # still anchor the same local comparison on the axis actually tested.
        refuted={x["candidate"]:x for x in group["members"] if x["status"]=="locally_refuted"}
        for (scope,batch),declared in batches.items():
            if scope!=tuple(group["scope"]):
                continue
            for axis in ("M","L"):
                targets=[d for d in declared if d.candidate in active and d.condition==axis
                         and active[d.candidate]["conditions"][axis]["verdict"]=="unknown"]
                tested={d.candidate for d in targets}
                untested=active.keys()-tested
                if not tested:
                    continue
                negative={}
                for h, row in sorted(refuted.items()):
                    conditions=row["conditions"]
                    finding=conditions[axis]
                    if (finding["verdict"]!="refuted" or not finding["negative"]
                            or finding["positive"]
                            or any(f["verdict"]=="conflict" or f["source_conflicts"]
                                   for f in conditions.values())):
                        continue
                    # Exact validator scope is required above. Also require
                    # a shared verified B receipt, not a matching object name.
                    shared=sorted(set(conditions["B"]["positive"]).intersection(
                        *(active[target]["conditions"]["B"]["positive"] for target in sorted(tested))))
                    if shared:
                        negative[h]=dict(candidate=h,negative_refs=finding["negative"],
                                         shared_object_refs=shared)
                captured=matching_capacity_controls(group,targets,axis)
                if not untested and not negative and not captured:
                    continue
                # A known value from its own verified source is an anchor,
                # not a different pair count nor proof that causes exclude.
                known=sorted(h for h in untested
                             if active[h]["conditions"][axis]["verdict"]=="supported"
                             and active[h]["conditions"][axis]["positive"])
                # If both local mechanisms have actual witnesses, another
                # mechanism probe cannot distinguish their incident effects.
                # Prefer a declared test of one open linkage instead. No
                # preference for another inventory or a bare L declaration.
                mechanisms = {h for h, x in active.items()
                              if x["conditions"]["M"]["verdict"] == "supported"
                              and x["conditions"]["M"]["positive"]}
                linked_test = (axis == "L" and bool(tested & mechanisms)
                               and bool(untested & mechanisms))
                tests.append(dict(scope=group["scope"],condition=axis,
                    targets=sorted(tested),other_candidates=sorted(untested),
                    independently_supported_comparators=known,batch=sorted(batch),
                    **(dict(local_refuted_comparators=list(negative.values()),
                            incident_equivalence="not_inferred") if negative else {}),
                    **(dict(captured_predicate_comparators=captured) if captured else {}),
                    declared_capability="direct_discriminator",
                    validator_predicates=sorted({d.validator+":"+d.predicate for d in targets}),
                    declaration_anchor_refs=sorted({r for d in targets for r in d.basis_refs}),
                    coverage="unknown",relation="may_cooccur_not_assumed_exclusive",
                    interpretation="partial_local_discriminator_not_elimination",
                    linkage_between_supported_mechanisms=linked_test,
                    priority=3 if linked_test else 2 if known or negative or captured else 1))
    return sorted(tests,key=lambda r:(-r["priority"],r["scope"],r["condition"],r["targets"],r["batch"]))


def receipt_continuation(checks,state,eligible,original,quality):
    """Use only a unique, equal-quality continuation of fresh verified progress."""
    actions=state.get("A") or []
    refs=state.get("E") or []
    if not actions or not refs or original not in quality or state.get("conflicts"):
        return None
    last=actions[-1]
    ref=refs[-1]
    effect=last.get("effect") or {}
    if (type(ref) is not int or not ref or last.get("ref")!=ref
            or last.get("status")!="observed" or effect.get("receipt")!=ref
            or effect.get("outcome") not in {"receipt_bound_object_verdict","receipt_bound_key_verdict"}
            or any(effect.get(k) for k in ("lost","lost_local_contrasts","conflicts"))
            or last.get("measurement_provenance")):
        return None
    targets=set()
    for change in effect.get("attributed",()):
        h=change["candidate"]
        k=change["condition"]
        values=state.get("V",{}).get(h,{})
        conditions=state.get("Q",{}).get(h,{}).get("conditions",{})
        if (k not in ("B","M") or change["after"]!="supported"
                or ref not in change.get("refs",()) or ref not in conditions.get(k,{}).get("positive",())
                or values.get("B")!="supported" or values.get(k)!="supported"
                or any(values.get(axis) in ("conflict","refuted") for axis in "BMLX")):
            continue
        for axis in (("M","L") if k=="B" else ("L",)):
            if values.get(axis)=="unknown":
                targets.add((h,axis))
    winners=set()
    for check in checks:
        sig=check.signature
        if (sig not in eligible or quality.get(sig)!=quality[original]
                or tuple(getattr(check,"evidence_refs",()))!=(ref,)):
            continue
        if targets.intersection(obligations(check,checks,None)):
            winners.add(sig)
    if len(winners)==1:
        return dict(receipt=ref,selected=next(iter(winners)))


def rank_typed(checks,state,remaining,eligible,original,distances,quality=None):
    population=state["candidate_sets"]
    opportunities={c.signature:nway_tests(c,checks,remaining,population)
                   for c in checks if c.signature in eligible}
    profile=lambda s:max((x["priority"] for x in opportunities[s]),default=0)
    selected=original
    best=max((profile(s) for s in opportunities),default=0)
    # No feedback bonus can override a typed discriminator.
    if original in opportunities and best>profile(original):
        selected=min(s for s in opportunities if profile(s)==best)
    progress=None
    if not best and len(opportunities)>1 and quality:
        progress=receipt_continuation(checks,state,eligible,original,quality)
        if progress:
            selected=progress["selected"]
    return dict(previous=original,selected=selected,changed=selected!=original,
                **({"receipt_continuation":progress} if progress else {}),
                eligible_actions=len(opportunities),typed_set_count=len(population.get("sets",[])),
                nway_test_opportunities=opportunities,selected_nway_tests=opportunities.get(selected,[]),
                status="admitted_partial_discriminator" if best else "no_admitted_typed_discriminator",
                scope="ordinal_declared_action_priority_not_expected_information_gain_or_candidate_rank")


def rank_in_planner(checks,state,remaining,eligible,original,quality,distances):
    """Prefer a feasible candidate-specific test over non-comparative coverage.

    The caller preserves joint ranks, explicit linkage/certificate priorities
    and complete search. Within that protected pool, a bound M/L comparison
    opportunity can outrank greater ordinary coverage. Do not multiply value
    by the number of model-proposed pairs or claim expected probabilities.
    """
    if "candidate_sets" in state:
        return rank_typed(checks,state,remaining,eligible,original,distances,quality)
    # Backward compatibility for historical callers that only provide
    # semantic comparison state. Live OnlineLedger always exposes typed sets.
    pool=[c for c in checks if c.signature in eligible]
    pairs=live_pairs(state)
    targets={c.signature:pair_targets(c,checks,remaining,state) for c in pool}
    ranked={s for s,rows in targets.items() if rows}
    selected=original
    if ranked and original not in ranked:
        selected=min(ranked,key=lambda s:(-profile(
            next(c for c in pool if c.signature==s),checks,remaining,state["V"]),s))
    elif not ranked:
        # Preserve the previous bound-local-gap tie-break, but only on the
        # actual eligible pool and before final selection fields are built.
        equal=[c for c in pool if quality.get(c.signature)==quality.get(original)]
        scores={c.signature:profile(c,checks,remaining,state["V"]) for c in equal}
        if original in scores and max(scores.values(),default=0)>scores[original]:
            selected=min(s for s,v in scores.items() if v==max(scores.values()))
    return dict(previous=original,selected=selected,changed=selected!=original,
                bound_pairs=[list(p) for p in pairs],eligible_actions=len(pool),
                pair_test_opportunities=targets,selected_pair_tests=targets.get(selected,[]),
                status=("targeted_pair_test_available" if ranked else
                        "no_admitted_pair_test" if pairs else "no_bound_shared_source_pair"),
                scope="nominal_candidate_test_not_verified_discrimination")
