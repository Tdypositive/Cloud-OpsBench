"""Advisory fallback for independently admitted semantic candidate gaps.

Only existing validator-declared local obligations enter this fallback.
No model-generated tool arguments, generic discovery or automatic dispatch.
A missing offer is not evidence against a hypothesis.
"""
from advisor_plan import candidate_choices


def supported_semantic_ids(ledger):
    return {h["canonical_identity"] for h in ledger.state.get("semantic",{}).get("H_proposed",{}).values()
            if h.get("canonical_status")=="mapped"
            and any(e["direction"]=="supports" for e in h["edges"])}


def frontier_key(ledger):
    if not hasattr(ledger,"semantic_evaluated"):
        return ()
    ids=supported_semantic_ids(ledger)
    return tuple(sorted((c.identity,tuple((k,v.value) for k,v in c.conditions.items()))
                        for c,_ in ledger.semantic_evaluated if c.identity in ids))


def candidate_frontier(ledger,registry,remaining):
    if remaining<=0 or not hasattr(ledger,"semantic_evaluated"):
        return []
    ids=supported_semantic_ids(ledger)
    rows={}
    for c,info in ledger.semantic_evaluated:
        if c.identity not in ids or any(c.conditions[k] in ("refuted","conflict") for k in "BML"):
            continue
        unknown={k for k in "BML" if c.conditions[k]=="unknown"}
        if not unknown:
            continue
        planned=candidate_choices([(c,info)],ledger,registry,remaining,
                                  defer_aggregate_only_discovery=True)
        if not planned:
            continue
        checks={a.signature:a for a in planned[1]}
        for a in checks.values():
            # Require actual declared condition obligations, not discovery
            # or a hypothetical model claim. Respect each complete AND group.
            for label,goal,condition in a.condition_groups:
                if condition not in unknown or a.signature not in goal or len(goal)>remaining or not goal<=checks.keys():
                    continue
                if not all((label,goal,condition) in checks[s].condition_groups for s in goal):
                    continue
                group=tuple(sorted(goal))
                identity=(a.signature,group)
                row=rows.setdefault(identity,dict(tool=a.tool,arguments=a.arguments,basis_refs=list(a.evidence_refs),
                    minimum_batch_reads=len(goal),role="semantic_candidate_gap_advice",
                    required_batch=[dict(tool=checks[s].tool,arguments=checks[s].arguments,
                                        basis_refs=list(checks[s].evidence_refs)) for s in group],
                    goals=[]))
                obligation=dict(candidate=c.identity,condition=condition)
                if obligation not in row["goals"]:
                    row["goals"].append(obligation)
    # Qualitative ordering only: direct mechanism/linkage before identity,
    # then smaller complete batch; no invented success probability.
    return sorted(rows.values(),key=lambda r:(not any(g["condition"] in "ML" for g in r["goals"]),
                                               r["minimum_batch_reads"],r["tool"],str(r["arguments"])))
