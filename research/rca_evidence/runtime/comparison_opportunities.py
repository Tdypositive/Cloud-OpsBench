"""Observation-conditioned comparison opportunities, independent of lead cause.

Domain validators expose actual scoped comparison inputs; the stop controller
does not enumerate pairs of fault labels. These opportunities are not causal
findings, replacement diagnoses, ranking decisions, or acceptance certificates.
"""
from asrs_code_defect import oom_source_inquiries


def source_comparisons(ledger,app):
    for offers in oom_source_inquiries(ledger,app):
        yield {"kind":"observed_source_comparison_input","offers":offers,
               "goal":"A scoped container OOM observation does not distinguish resource configuration from abnormal application demand. Inspect displayed source to compare these possibilities; do not infer either cause from OOM alone."}


def resource_comparisons(ledger,evaluated,proposed,app):
    from performance_semantic_review import prepare_packet
    from performance_code_scope import semantic_source_checks
    for rival,detail in evaluated:
        if (rival.identity==proposed or rival.scope!="snapshot"
                or rival.identity.partition("@")[2]!="app/"+app
                or detail.get("validator")!="snapshot_performance_context"
                or rival.conditions["B"]!="supported"
                or any(v in {"conflict","refuted"} for v in rival.conditions.values())):
            continue
        # This provider understands the validated CPU comparator only.
        # It is not conditional on any particular *submitted* fault label.
        if not rival.identity.startswith("pod_cpu_overload@app/"):
            continue
        signal=detail.get("mechanism_indication") or {}
        refs=signal.get("refs") or []
        if len(refs)!=1 or not signal.get("latency_increases") or refs[0] not in rival.binding.positive:
            continue
        goal=("The same application has observed CPU throttling, increased CPU use and latency. "
              "Reconsider resource pressure, code demand and other mechanisms using the actual receipts. "
              "Co-observation does not prove the replacement cause.")
        prepared=prepare_packet(ledger,rival,detail)
        if prepared["packet"] is not None:
            yield {"kind":"same_object_reconsideration","offers":[],"ready":True,
                   "indication":{"family":"resource_pressure","signal_refs":refs,
                                 "scope":"observed_aggregate_not_causal_proof"},
                   "goal":goal}
        else:
            offers=semantic_source_checks(ledger,app,refs[0])
            if offers:
                yield {"kind":"same_object_comparison_input","offers":offers,"goal":goal}


def comparison_opportunities(ledger,evaluated,proposed):
    target=proposed.partition("@")[2]
    if not target.startswith("app/") or not target[4:]:
        return
    app=target[4:]
    lead=next((c for c,_ in evaluated if c.identity==proposed),None)
    if (lead is None or lead.scope!="snapshot"
            or any(v in {"conflict","refuted"} for v in lead.conditions.values())
            or not any(lead.conditions[k]=="unknown" for k in "BML")):
        return
    # A source investigation with a missing local effect may have an
    # observed request-entry topology input. Report the obligation; ASRS
    # does not dispatch or rank tools. CDEA consumes the same provider.
    from incident_dependency_inputs import incident_dependency_inquiries
    for offer in incident_dependency_inquiries(ledger,app):
        yield {"kind":"incident_dependency_input","offers":[offer],
               "goal":"An observed request failure and a bound source investigation lack incident association context. Inspect fresh scoped dependency evidence if available; topology alone cannot prove propagation."}
    yield from source_comparisons(ledger,app)
    yield from resource_comparisons(ledger,evaluated,proposed,app)
