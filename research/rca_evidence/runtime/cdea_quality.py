"""Quality-first nominal planning over admitted evidence obligations.

A goal is a test opportunity, NOT a successful observation or proof.
Independently reachable groups need not be jointly reachable. No probabilities,
labels, future cache keys, or predicted observation contents are used.
"""
MAX_TARGET_SEARCHES = 256


def rank_evidence_actions(known, feasible, relevant, branches, remaining,
                          *, expand, completion_distance):
    """For each first action, test relevant declared goals independently.

    Use goal-specific prerequisite closure: a cheap unrelated action
    cannot claim credit merely because a later action could test the goal.
    Collapse equivalent batch groups before counting; distinct hypotheses
    sharing a batch do not multiply its value.
    """
    typed = [b for b in branches if b.decision_test or b.condition_targets]
    if not typed:
        return None
    results = {a.signature: {"decision_groups":set(), "condition_tests":set(),
                              "typed_groups":set(), "immediate_groups":set()}
               for a in feasible}
    searches=0
    for b in typed:
        closure=expand(set(b.slots)-known,relevant,backward=True)-known
        local=[a for a in relevant if a.outputs & closure]
        for a in feasible:
            if not (a.outputs-known) & closure:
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
            if b.slots <= known | a.outputs:
                row["immediate_groups"].add(b.direction)
    ranks={key:tuple(len(row[k]) for k in ("decision_groups","condition_tests",
                                          "typed_groups","immediate_groups"))
           for key,row in results.items()}
    return {"status":"evaluated","searches":searches,"ranks":ranks}
