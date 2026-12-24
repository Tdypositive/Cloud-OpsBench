"""Compare model-cited sources without converting claims to evidence verdicts.

A shared receipt is not necessarily a shared fact: distinguish overlapping
literal spans from distinct spans in the same raw source. The same object
or mechanism is a comparison axis, not proof of mutually exclusive causes.
"""
from collections import defaultdict
from itertools import combinations


def claim_comparisons(semantic, values, *, query_contract=None):
    claims={}
    for h in semantic.get("H_proposed",{}).values():
        if h.get("canonical_status")!="mapped":
            continue
        identity=h["canonical_identity"]
        if any(values.get(identity,{}).get(k) in ("refuted","conflict") for k in "BML"):
            continue
        spans=defaultdict(set)
        for edge in h["edges"]:
            if (edge["direction"]!="supports" or edge["condition"] not in ("M","L")
                    or edge.get("independent_candidate_check") in ("disagrees","conflict")):
                continue
            for c in edge["citations"]:
                digest=c["observation_sha256"]
                q=(query_contract.active_query(c["tool"],c["arguments"]) if query_contract is not None else None)
                # Equal bytes under different active query scopes are not
                # a shared literal source. Pending and legacy stay unchanged.
                if q is not None:
                    import json
                    digest=json.dumps([q,digest],ensure_ascii=False,separators=(",",":"))
                spans[digest].add((c["start"],c["end"],c["ref"]))
        if spans:
            claims[identity]=(h["object"],h["mechanism"],spans)
    rows=[]
    for a,b in combinations(sorted(claims),2):
        obj_a,mech_a,sa=claims[a]
        obj_b,mech_b,sb=claims[b]
        if obj_a==obj_b and mech_a!=mech_b:
            axis="mechanism"
        elif mech_a==mech_b and obj_a!=obj_b:
            axis="location"
        else:
            continue
        common=sorted(sa.keys() & sb.keys())
        if not common:
            continue
        common_refs=set()
        overlapping_refs=set()
        for digest in common:
            for start,end,ref in sa[digest]:
                for other_start,other_end,other_ref in sb[digest]:
                    common_refs.update((ref,other_ref))
                    if max(start,other_start)<min(end,other_end):
                        overlapping_refs.update((ref,other_ref))
        separate=lambda x,y:sorted({ref for digest in x.keys()-y.keys() for _,_,ref in x[digest]})
        rows.append(dict(candidates=[a,b],axis=axis,shared_source_refs=sorted(common_refs),
                         overlapping_literal_refs=sorted(overlapping_refs),
                         separately_cited_source_refs=[separate(sa,sb),separate(sb,sa)],
                         scope="shared_claim_sources_not_verified_discrimination_or_exclusion"))
    return rows


def comparison_delta(rows, delivered, limit=3):
    """Retain undelivered changes for the next request; clear withdrawn pairs."""
    current={tuple(row["candidates"]):row for row in rows}
    changed=[current[k] for k in sorted(current) if current[k]!=delivered.get(k)]
    removed=sorted(set(delivered)-set(current))
    new=dict(delivered)
    for row in changed[:limit]:
        new[tuple(row["candidates"])]=row
    for key in removed[:limit]:
        del new[key]
    return dict(changed=changed[:limit],withdrawn=[list(k) for k in removed[:limit]],
                pending=max(0,len(changed)-limit)+max(0,len(removed)-limit)),new

def local_counterevidence(candidates, questions, observed, limit=4):
    """A snapshot finding can explain withdrawal, never incident elimination."""
    rows=[]
    for h in sorted(set(candidates)):
        question=questions.get(h,{})
        for axis in "BML":
            f=question.get("conditions",{}).get(axis,{})
            verdict=f.get("verdict")
            if verdict=="refuted":
                refs=f.get("negative",())
            elif verdict=="conflict":
                refs=(*f.get("source_conflicts",()),*f.get("positive",()),*f.get("negative",()))
            else:
                continue
            refs=sorted({ref for ref in refs if type(ref) is int and ref in observed})
            if refs:
                rows.append(dict(candidate=h,axis=axis,verdict=verdict,refs=refs[:3],
                                 validator=question.get("validator"),local_scope=question.get("scope")))
    return rows[:limit]


def withdrawal_context(withdrawn, questions, observed):
    """A missing, conflicted or inactive pair is no longer a prompt comparison."""
    return [dict(candidates=list(pair),status="comparison_no_longer_displayed",
                 current_local_counterevidence=local_counterevidence(pair,questions,observed),
                 same_incident="unverified",global_exclusion="not_inferred")
            for pair in dict.fromkeys(tuple(pair) for pair in withdrawn)]
