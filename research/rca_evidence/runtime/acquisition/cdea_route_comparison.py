"""Receipt-bound CDEA local route comparison, never request attribution."""
from asrs_workload import SERVICE_CAUSES, SELECTOR, PROTOCOL

DOMAIN = "bound_service_backend_declared_route_predicates"


def route_comparison_update(evaluated, recent, observed):
    """Project the existing snapshot validator's bounded discrimination.

    The model can use a checked selector/port/protocol contrast instead of
    re-asking what the same configuration says. This is not an observation
    of request execution, listener inventory, same attempt or root cause.
    """
    fresh={}
    for action in recent:
        if (action["ref"] not in observed or
                action["effect"]["outcome"] in ("repeat","unavailable")):
            continue
        for change in action["effect"]["attributed"]:
            if change["condition"]=="L" and change["after"]=="supported":
                fresh.setdefault(change["candidate"],set()).add(action["ref"])
    if not fresh:
        return []
    indexed={c.identity:(c,info) for c,info in evaluated
             if info.get("validator")=="snapshot_service"}
    rows=[]
    for identity, current_refs in sorted(fresh.items()):
        if identity not in indexed:
            continue
        c,info=indexed[identity]
        cause,_,target=identity.partition("@")
        scope=info.get("competition_scope_key")
        certificate=info.get("bounded_discrimination",{})
        refs=set(certificate.get("coverage_refs",()))
        if (cause not in (SELECTOR,PROTOCOL) or not scope
                or certificate.get("domain")!=DOMAIN or not refs
                or not refs<=observed or not refs<=c.binding.positive
                or any(c.conditions[k]!="supported" for k in "BML")
                or any(v=="conflict" for v in c.conditions.values())):
            continue
        witnessed=sorted(current_refs & refs & c.linkage.positive)
        if not witnessed:
            continue
        controls=certificate.get("rival_counterwitnesses",{})
        if set(controls)!=SERVICE_CAUSES-{cause}:
            continue
        local=[]
        for rival, details in sorted(controls.items()):
            peer_id=rival+"@"+target
            if peer_id not in indexed:
                break
            peer,other=indexed[peer_id]
            control_refs=set(details.get("refs",()))
            if (other.get("competition_scope_key")!=scope or peer.binding.verdict!="supported"
                    or peer.linkage.verdict=="supported"
                    or any(v=="conflict" for v in peer.conditions.values())
                    or not details.get("predicate") or not control_refs
                    or not control_refs<=refs.intersection(peer.binding.positive)):
                break
            local.append(dict(candidate=peer_id,reported_predicate=details["predicate"],
                              refs=sorted(control_refs)))
        if len(local)==len(controls):
            rows.append(dict(captured_scope=scope,domain=DOMAIN,locally_supported=identity,
                             local_counterwitnesses=local,receipt_refs=sorted(refs),
                             new_refs=witnessed,limits=certificate["limits"],
                             request_failure="unverified",global_exclusion="not_inferred"))
    return rows[:2]
