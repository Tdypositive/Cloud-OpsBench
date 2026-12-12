"""Symmetric localization inputs, not fault attribution or ranking.

Reuse validated comparison questions. Never infer a faulty object from
metric magnitude, affected-workload placement or static dependency alone.
Only prompt representation changes; planner and stopping remain untouched.
"""
from copy import deepcopy


def scope_comparison(question, verdicts):
    """Project each observed or relation-derived location on the same basis."""
    q=deepcopy(question)
    if q.get("goal")!="explain_network_scope_and_mechanism":
        return q
    comparison=q.get("node_comparison",{})
    origins=comparison.get("origins",{})
    placement=q.get("placement",{})
    alert_refs=q.get("basis_refs",[])
    rows=[]
    for node in sorted(origins):
        basis=origins[node]
        direct="tcp_retransmission" in basis
        apps=sorted(x.partition(":")[2] for x in basis if x.startswith("placement_of:"))
        candidates={cause:verdicts.get(cause+"@"+node,{k:"unknown" for k in "BMLX"})
                    for cause in sorted(comparison.get("mechanisms_to_compare",[]))}
        rows.append(dict(location=node,
            observed_here={"tcp_retransmission":alert_refs} if direct else {},
            related_affected_objects=[dict(app=app,alert_refs=alert_refs,
                 placement_refs=placement.get("basis_refs",[])) for app in apps],
            independent_candidate_verdicts=candidates))
    q.pop("node_comparison",None)
    # Placement joins are already represented per row; keep missing scopes,
    # conflict flags and all other information. The complete state is retained.
    q["location_comparison"]={
        "rows":rows,
        "same_observation_basis":True,
        "unresolved_affected_objects":sorted(app for app in set(q.get("latency_scopes",[]))
                                             if not placement.get("app_nodes",{}).get(app)),
        "interpretation":"observed_here is a signal, related_affected_objects is placement, neither is fault attribution; empty means no such observed input, not refutation",
        "comparison_task":"Compare each location using both signal origin and affected-object relations. Identify evidence distinguishing fault origin from symptom location. Do not rank by signal presence, counts, magnitude or placement alone."
    }
    # Keep all direct discriminator, placement availability and unmodeled tool
    # fields; the static channel catalogue repeats the native tool descriptions.
    if "observability" in q:
        q["observability"].pop("context_channels",None)
    return q
