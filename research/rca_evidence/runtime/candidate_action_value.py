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
