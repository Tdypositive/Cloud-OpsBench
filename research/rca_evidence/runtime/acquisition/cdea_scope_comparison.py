"""Symmetric localization inputs, not fault attribution or ranking.

Reuse validated comparison questions. Never infer a faulty object from
metric magnitude, affected-workload placement or static dependency alone.
Only prompt representation changes; planner and stopping remain untouched.
"""
from copy import deepcopy


DIRECT_CHANNELS = {
    "path_scoped_network_delay":"path_delay",
    "path_scoped_packet_loss_rate":"path_loss_rate",
    "executed_request_path":"executed_path",
}


def _verified_path_views(question, observations, admitted_refs):
    """Render independently validated path records, not raw logs or model claims.

    This projection is deliberately not a validator or registry capability.
    Current native acquisition supplies no such network-path records. If a
    trusted validator supplies records in future, enforce the presentation
    boundary as well: same incident window/basis, visible receipt identity,
    scoped node and per-channel validation. Scope/hash qualification is the
    caller's validator responsibility; at render we require admitted refs.
    A measurement is not causal proof.
    """
    window=question.get("window")
    basis=set(question.get("basis_refs",[]))
    nodes=set(question.get("node_comparison",{}).get("origins",{}))
    capabilities=question.get("observability",{}).get("direct_discriminators",{})
    rows={}
    for record in observations:
        if not isinstance(record,dict):
            continue
        channel,node=record.get("channel"),record.get("node")
        refs=record.get("refs")
        if (not isinstance(window,str) or record.get("window")!=window or node not in nodes
                or type(record.get("incident_ref")) is not int or record["incident_ref"] not in basis
                or channel not in DIRECT_CHANNELS or capabilities.get(channel)!="verified_observation"
                or record.get("status")!="verified_in_scope"
                or not isinstance(refs,list) or not refs
                or any(type(ref) is not int or ref==0 or ref not in admitted_refs for ref in refs)):
            continue
        rows.setdefault((node,DIRECT_CHANNELS[channel]),set()).update(refs)
    return rows


def scope_comparison(question, verdicts, *, verified_path_observations=(), admitted_path_refs=()):
    """Project each observed or relation-derived location on the same basis."""
    q=deepcopy(question)
    if q.get("goal")!="explain_network_scope_and_mechanism":
        return q
    comparison=q.get("node_comparison",{})
    origins=comparison.get("origins",{})
    placement=q.get("placement",{})
    alert_refs=q.get("basis_refs",[])
    path_views=_verified_path_views(q,verified_path_observations,set(admitted_path_refs))
    configured=q.get("observability",{}).get("direct_discriminators",{})
    rows=[]
    for node in sorted(origins):
        basis=origins[node]
        direct="tcp_retransmission" in basis
        apps=sorted({x.partition(":")[2] for x in basis if x.startswith("placement_of:")})
        candidates={cause:verdicts.get(cause+"@"+node,{k:"unknown" for k in "BMLX"})
                    for cause in sorted(comparison.get("mechanisms_to_compare",[]))}
        path_refs={alias:sorted(path_views[node,alias]) for alias in DIRECT_CHANNELS.values()
                   if (node,alias) in path_views}
        rows.append(dict(location=node,
            incident_path_refs=path_refs,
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
        "direct_evidence_status":{
            alias:("verified_same_window_input" if any((node,alias) in path_views for node in origins)
                   else "no_validated_source" if configured.get(channel)=="no_validated_acquisition_path"
                   else "unknown")
            for channel,alias in DIRECT_CHANNELS.items()
        },
        "unresolved_affected_objects":sorted(app for app in set(q.get("latency_scopes",[]))
                                             if not placement.get("app_nodes",{}).get(app)),
        "interpretation":"Signal origin, affected placement and same-incident path observations are distinct; none alone proves cause. TCP retransmission is not measured loss or delay; missing is not refutation.",
        "comparison_task":"Contrast path delay and path loss separately. Without a validated discriminator, leave them unresolved; do not repeat equivalent checks or rank locations by signal, counts or placement."
    }
    # Keep all direct discriminator, placement availability and unmodeled tool
    # fields; the static channel catalogue repeats the native tool descriptions.
    if "observability" in q:
        q["observability"].pop("context_channels",None)
    return q


def reconsideration(ledger,recent,questions):
    """Advisory checkpoint on a new source read while a scope question is unresolved.

    Reuse the existing network-scope admission and independent-anchor
    predicates; do not claim a native investigation is irrelevant, block
    it, or infer that a missing measurement refutes a candidate. This
    adapter applies only to questions with validated capability metadata.
    """
    observed={e["step"]:e for e in ledger.entries
              if e["status"]=="observed" and not e.get("error")}
    source_refs=[a["ref"] for a in recent if a["ref"]>0
                 and a["ref"] in observed
                 and a["tool"] in ("ListCodeFiles","GetSourceCode")
                 and a["effect"]["outcome"] not in ("repeat","unavailable")]
    if not source_refs:
        return []
    from cdea_diagnostic_goals import network_only_scopes
    context_only=network_only_scopes(ledger)
    if not context_only:
        return []
    rows=[]
    for q in questions:
        capabilities=q.get("observability",{})
        direct=capabilities.get("direct_discriminators",{})
        if (q.get("goal")!="explain_network_scope_and_mechanism" or not direct
                or any(s!="no_validated_acquisition_path" for s in direct.values())
                or capabilities.get("placement_acquisition") not in
                    ("observed_context_not_fault_localization","no_current_novel_context_path")):
            continue
        basis=q.get("basis_refs",[])
        if not basis or not set(basis)<=observed.keys():
            continue
        targets={f["target"][4:] for f in ledger.state["F"]
                 if f.get("window")==q.get("window")
                 and f.get("target","").startswith("app/")}
        for ref in source_refs:
            app=observed[ref]["args"].get("app_name")
            if app not in context_only or app not in targets:
                continue
            # Independently supported local mechanisms or linkage may make
            # source investigation material even without a typed effect.
            if any(h.partition("@")[2]=="app/"+app and
                   v.get("B")=="supported" and any(v.get(k)=="supported" for k in "ML")
                   for h,v in ledger.state["V"].items()):
                continue
            rows.append(dict(goal=q["goal"],basis_refs=basis,source_ref=ref,target="app/"+app,
                             missing_validated_discriminators=sorted(direct),
                             scope="no_independent_local_anchor_recognized_by_current_planner"))
    return rows


def deliver_reconsiderations(rows, previous, *, limit=3):
    """Deliver each evidence situation, not a copy for every source read."""
    changed = {}
    for row in rows:
        key = (row["goal"], row["target"], row["scope"])
        signature = (tuple(sorted(set(row["basis_refs"]))),
                     tuple(sorted(set(row["missing_validated_discriminators"]))))
        if previous.get(key) != signature:
            changed[key] = (signature, row)
    selected = list(changed.items())[-limit:] if limit else []
    for key, (signature, _) in selected:
        previous[key] = signature
    return [row for _, (_, row) in selected], len(changed) - len(selected)
