"""Quality-first planning on admitted goals, not predicted observations.

Scores refer to one attainable nominal plan. They neither estimate
probability nor establish successful observations or causal evidence.
"""
MAX_TARGET_SEARCHES = 256
MAX_JOINT_STATES = 4096


def goal_profile(branches, state):
    complete=[b for b in branches if b.slots <= state]
    return ({p for b in complete for p in b.competition_targets},
            {b.direction for b in complete if b.decision_test},
            {(b.direction,k) for b in complete for k in b.condition_targets},
            {b.direction for b in complete})


def rank_evidence_actions(known, feasible, relevant, branches, remaining,
                          *, expand, completion_distance):
    """Keep the original independently reachable score for audit and tests.

    For explicit competition obligations, additionally search joint plans.
    No credit for a first action whose output cannot contribute to any
    completed goal in the plan. Replan on the actual returned observation.
    """
    typed=[b for b in branches if b.decision_test or b.condition_targets or b.competition_targets]
    if not typed:
        return None
    results={a.signature:{"decision_groups":set(),"condition_tests":set(),
                          "typed_groups":set(),"immediate_groups":set()} for a in feasible}
    searches=0
    for b in typed:
        closure=expand(set(b.slots)-known,relevant,backward=True)-known
        local=[a for a in relevant if a.outputs & closure]
        for a in feasible:
            if not (a.outputs-known)&closure:
                continue
            searches+=1
            if searches>MAX_TARGET_SEARCHES:
                return {"status":"search_limited","searches":searches-1}
            distance,truncated=completion_distance(known,a,local,(b,),remaining)
            if truncated:
                return {"status":"search_limited","searches":searches}
            if distance is None:
                continue
            row=results[a.signature]
            if b.decision_test:
                row["decision_groups"].add(b.direction)
            row["condition_tests"].update((b.direction,k) for k in b.condition_targets)
            row["typed_groups"].add(b.direction)
            if b.slots <= known|a.outputs:
                row["immediate_groups"].add(b.direction)
    ranks={key:tuple(len(row[k]) for k in ("decision_groups","condition_tests","typed_groups","immediate_groups"))
           for key,row in results.items()}
    return {"status":"evaluated","searches":searches,"ranks":ranks}


def joint_profiles(known, feasible, relevant, branches, remaining, *, expand):
    """Maximize distinct jointly completed tests on one useful nominal path.

    Track a counterfactual slot set for the same subsequent action sequence
    without the first action. A goal is attributable to the first action
    only when it completes in the full sequence but not the counterfactual.
    This is structural contribution, not a causal counterfactual about faults.
    Shared downstream goals are credited once; alternative paths cannot
    falsely contribute if the identical suffix already supplies the goal.
    """
    from collections import deque
    typed=[b for b in branches if b.decision_test or b.condition_targets or b.competition_targets]
    if not typed:
        return None
    closure=expand(set().union(*(b.slots-known for b in typed)),relevant,backward=True)-known
    local=[a for a in relevant if a.outputs&closure]
    ranks={}
    states=0
    for first in feasible:
        best=(0,0,0,0)
        if not first.outputs&closure:
            ranks[first.signature]=best
            continue
        initial=(frozenset(known|first.outputs),frozenset(known))
        queue=deque([(initial,1)])
        seen={initial}
        while queue:
            (full,without),cost=queue.popleft()
            states+=1
            if states>MAX_JOINT_STATES:
                return {"status":"search_limited","states":states-1}
            full_profile=goal_profile(typed,full)
            absent_profile=goal_profile(typed,without)
            # Deduplicate by obligation, not branch: an alternative
            # completed without first action discharges the same goal.
            best=max(best,tuple(len(a-b) for a,b in zip(full_profile,absent_profile)))
            if cost>=remaining:
                continue
            for a in local:
                if a.signature==first.signature or not a.prerequisites<=full or not a.outputs-full:
                    continue
                successor=(full|a.outputs,without|a.outputs if a.prerequisites<=without else without)
                if successor not in seen:
                    seen.add(successor)
                    queue.append((successor,cost+1))
        ranks[first.signature]=best
    return {"status":"evaluated","states":states,"ranks":ranks}
