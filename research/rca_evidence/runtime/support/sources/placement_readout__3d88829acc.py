"""Report observed placement witnesses separately from incident chronology."""

from dataclasses import replace
from itertools import combinations

from scope_gate import assess_scope


def minimal_blocker_sets(nodes, blocked_nodes):
    domain = set(nodes)
    if not domain:
        return []
    sets = {condition: set(blocked) & domain for condition, blocked in blocked_nodes.items() if blocked}
    witnesses = []
    for length in range(1, len(sets) + 1):
        for conditions in combinations(sorted(sets), length):
            if any(set(witness) <= set(conditions) for witness in witnesses):
                continue
            if set().union(*(sets[key] for key in conditions)) == domain:
                witnesses.append(conditions)
    return [list(witness) for witness in witnesses]


def assess_with_placement_readout(ledger, candidate):
    finding = assess_scope(ledger, candidate)
    nodes = finding.details.get("nodes")
    if not nodes or "blocked_nodes" not in finding.details:
        return finding
    node_ref, inventory = ledger.latest("cluster")
    excluded = sorted({node["name"] for node in inventory["nodes"]} - set(nodes))
    witnesses = minimal_blocker_sets(nodes, finding.details["blocked_nodes"])
    readout = {"scope": finding.scope, "pod": finding.details["pod"], "source_steps": list(finding.refs),
               "observed_selector": finding.details["selector"], "excluded_by_observed_selector": excluded,
               "node_inventory_step": node_ref, "nodes_in_scope": nodes, "minimal_blocker_sets": witnesses,
               "unique_single_witness_in_modeled_constraints": len(witnesses) == 1 and len(witnesses[0]) == 1,
               "incident_first_cause": "unknown"}
    return replace(finding, details=finding.details | {"placement_readout": readout})
