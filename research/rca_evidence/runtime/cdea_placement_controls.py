"""CDEA-only comparison inputs from validated scheduler snapshots."""
from asrs_scheduling import CPU, MEMORY, SELECTOR, TAINT

CAPACITY_PREDICATE = "bound_pod_node_balance_vs_request"


def add_placement_controls(population, evaluated, observed):
    """Attach captured selector/taint clearance, not M/L/X verdicts.

    Compare the declared capacity test with what is already known on the
    very same surviving nodes. Do not treat eligibility under these two
    predicates as feasibility or historical same-attempt evidence.
    """
    by_scope = {}
    for candidate, info in evaluated:
        scope = info.get("competition_scope_key")
        if (info.get("validator")!="snapshot_scheduling" or not scope
                or candidate.identity.split("@",1)[0] not in (CPU,MEMORY)
                or candidate.binding.verdict!="supported"
                or candidate.mechanism.verdict!="unknown"
                or not set(candidate.binding.positive)<=observed):
            continue
        if not any(offer.get("cdea_read_capability",{}).get("predicate")==CAPACITY_PREDICATE
                   for offer in info.get("next_checks",())):
            continue
        domain=info.get("placement_domain",{})
        remaining=domain.get("remaining_nodes",[])
        refs=domain.get("refs",[])
        if (domain.get("scope")!="captured_node_inventory_not_attempt"
                or not remaining or not set(refs)<=observed
                or not set(candidate.binding.positive)<set(refs)):
            continue
        witnesses=info.get("placement_predicate_witnesses",{})
        controls=[]
        for predicate in (SELECTOR,TAINT):
            finding=witnesses.get(predicate,{})
            if (finding.get("clear_nodes")==remaining and finding.get("refs")==refs):
                controls.append(dict(predicate=predicate,nodes=remaining,refs=refs))
        if controls:
            by_scope.setdefault(tuple(scope),{})[candidate.identity]=controls
    return dict(population,sets=[
        dict(group,placement_controls=by_scope[tuple(group["scope"])])
        if group["kind"]=="bound_local" and tuple(group["scope"]) in by_scope else group
        for group in population["sets"]])


def matching_capacity_controls(group, targets, axis):
    """This local clear predicate can only rank the companion capacity M test."""
    if axis!="M":
        return []
    controls=group.get("placement_controls",{})
    return [dict(target=cap.candidate,reference_scope="captured_same_node_domain_not_attempt",
                 witnessed_clearance=matched)
            for cap in sorted(targets,key=lambda cap:cap.candidate)
            if cap.validator=="snapshot_scheduling" and cap.predicate==CAPACITY_PREDICATE
            and (matched:=[row for row in controls.get(cap.candidate,())
                           if cap.basis_refs and set(cap.basis_refs)<=set(row["refs"])])]
