"""Candidate-specific tie-break on already admitted, equally ranked actions."""

def obligations(check,pool,remaining):
    by_sig={c.signature:c for c in pool}
    result=set()
    for label,goal,h,k in getattr(check,"candidate_groups",()):
        item=(label,goal,h,k)
        if (check.signature in goal and 0<len(goal)<=remaining and goal<=by_sig.keys()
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
              and distances.get(c.signature)==distances[old]]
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
    comparison.update(cdea=selected,status="same" if selected==comparison["direct_fill"] else "different")
    return dict(decision,selected=selected,nominal_completion=direct,novel_nominal_slots=[selected],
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


def rank_in_planner(checks,state,remaining,eligible,original,quality,distances):
    """Prefer a feasible candidate-specific test over non-comparative coverage.

    The caller preserves joint ranks, explicit linkage/certificate priorities
    and complete search. Within that protected pool, a bound M/L comparison
    opportunity can outrank greater ordinary coverage. Do not multiply value
    by the number of model-proposed pairs or claim expected probabilities.
    """
    pool=[c for c in checks if c.signature in eligible]
    pairs=live_pairs(state)
    targets={c.signature:pair_targets(c,checks,remaining,state) for c in pool}
    ranked={s for s,rows in targets.items() if rows}
    selected=original
    if ranked and original not in ranked:
        selected=min(ranked,key=lambda s:(distances[s],-profile(
            next(c for c in pool if c.signature==s),checks,remaining,state["V"]),s))
    elif not ranked:
        # Preserve the previous bound-local-gap tie-break, but only on the
        # actual eligible pool and before final selection fields are built.
        equal=[c for c in pool if quality.get(c.signature)==quality.get(original)
               and distances[c.signature]==distances[original]]
        scores={c.signature:profile(c,checks,remaining,state["V"]) for c in equal}
        if original in scores and max(scores.values(),default=0)>scores[original]:
            selected=min(s for s,v in scores.items() if v==max(scores.values()))
    return dict(previous=original,selected=selected,changed=selected!=original,
                bound_pairs=[list(p) for p in pairs],eligible_actions=len(pool),
                pair_test_opportunities=targets,selected_pair_tests=targets.get(selected,[]),
                status=("targeted_pair_test_available" if ranked else
                        "no_admitted_pair_test" if pairs else "no_bound_shared_source_pair"),
                scope="nominal_candidate_test_not_verified_discrimination")
