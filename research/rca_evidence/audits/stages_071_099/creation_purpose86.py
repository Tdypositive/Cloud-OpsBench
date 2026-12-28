"""Development-only comparison of admission explanations, independent of stopping."""
from asrs_bounded import bounded_certificate
from asrs_relations import assess_relation
from cdea_actions import select_check
from cdea_candidate_sets import usable_refs
from cdea_creation_contrast import _active_pairs, _stage
from observation_helpers import resource_type


def group(ledger):
    """Only observed candidates from one bound controller. Preserve incomplete rivals."""
    rows = []
    for candidate,info in ledger.evaluated:
        scope = info.get("competition_scope_key") or []
        if (candidate.scope=="snapshot" and info.get("candidate_source")=="observed"
                and len(scope)==4 and scope[:2]==["creation",ledger.namespace]):
            rows.append((candidate,info))
    if not rows or len({tuple(i["competition_scope_key"]) for _,i in rows})!=1:
        return []
    return rows


def supported(candidate, axes):
    return all(candidate.conditions[k]=="supported" for k in axes)


def profile(ledger):
    rows = group(ledger)
    linked = [(c,i) for c,i in rows if supported(c,"BML")]
    local = set(c.identity for c,i in rows if supported(c,"BM"))
    flags = {c.identity:tuple(c.conditions[k].value for k in "BMLX") for c,i in rows}
    relations, older, bounded = {},False,False
    if len(linked)==1:
        lead,info = linked[0]
        for rival,other in rows:
            if lead.identity!=rival.identity:
                relations[rival.identity] = assess_relation(lead,info,rival,other).relation.value
        bounded = bool(bounded_certificate(lead,info))
        older = bool(_active_pairs(ledger,rows))
    return dict(flags=flags, mechanisms=sorted(local), linked=sorted(c.identity for c,_ in linked),
                relations=relations, ordered_pair=older, bounded=bounded,
                strict=any(supported(c,"BMLX") for c,i in rows))


def contrast(ledger,registry):
    """Re-use existing chronology and exact account/quantity checks after each receipt."""
    rows = group(ledger)
    if (not rows or ledger.state.get("conflicts") or ledger.state.get("conflicting_pods")
            or any("conflict" in c.conditions.values() for c,i in rows)
            or sum(supported(c,"BML") for c,i in rows)!=1):
        return None
    pairs = _active_pairs(ledger, rows)
    if len(pairs)!=1:
        return None
    stage = _stage(ledger,pairs[0])
    if not stage:
        return None
    role,wire,refs = stage
    if not refs <= usable_refs(ledger):
        return None
    admitted,_ = select_check([wire],ledger,registry)
    if not admitted:
        return None
    return role,admitted


def plan(ledger, registry, rows, reason, *, investigate_impact, check_rival):
    """Narrow offline ablation. Only override the sole eligible creation-impact offer."""
    if reason!="offer":
        return None
    first = rows[0]
    default = ("original",first["check"])
    if (len(rows)!=1 or first["goals"]!=["service_impact"]
            or first["check"]["tool"]!="GetResources"
            or first["check"]["arguments"]!={"resource_type":"endpoints","namespace":ledger.namespace}):
        return default
    candidates = group(ledger)
    linked = [(c,i) for c,i in candidates if supported(c,"BML")]
    if len(linked)!=1 or any("conflict" in c.conditions.values() for c,i in candidates):
        return default
    c,info = linked[0]
    ref = first["check"]["basis"]
    entry = next((e for e in ledger.entries if e["step"]==ref),None)
    if (ref not in usable_refs(ledger) or ref not in c.binding.positive
            or not entry or entry["tool"]!="DescribeResource"
            or resource_type(entry["args"])!="deployments"
            or entry["args"].get("namespace")!=ledger.namespace
            or entry["args"].get("name")!=info["competition_scope_key"][2]):
        return default
    if check_rival and (action:=contrast(ledger,registry)):
        return action
    return default if investigate_impact else None
