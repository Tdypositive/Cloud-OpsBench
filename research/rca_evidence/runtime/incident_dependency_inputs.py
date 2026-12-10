"""Observation-scoped dependency inputs, not fault or propagation proof.

A positive request error and complete displayed source investigation can
justify topology acquisition when a local effect is unavailable. No labels,
candidate cause, model review, hidden snapshot reads or stopping decisions.
"""
from asrs_scheduling import observed_rows,check,same_read
from asrs_code_defect import app_binding
from performance_code_scope import listed_paths,ledger_source_scope
from code_semantic_review import request_error_summary,effect_context
from observation_helpers import decode_log,action_key

def incident_dependency_inquiries(ledger,app=None):
    # Only the exact, consistent global alert envelope is a request anchor.
    ref,raw=same_read([(e["step"],raw) for e,raw in observed_rows(ledger)
                       if e["tool"]=="GetAlerts" and not e["args"]])
    if type(ref) is not int or not isinstance(raw,str):
        return []
    data=decode_log(raw)
    if (not isinstance(data,dict) or data.get("status")!="has_anomalies"
            or not isinstance(data.get("alerts"),list)
            or type(data.get("alert_count")) is not int
            or data["alert_count"]!=len(data["alerts"])):
        return []
    import re
    entries=sorted({r["entry_service"] for r in data["alerts"]
                    if isinstance(r,dict) and request_error_summary(r)
                    and re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?",r["entry_service"])})
    if not entries:
        return []
    targets=sorted({e["args"].get("app_name") for e,raw in observed_rows(ledger)
                    if e["tool"]=="ListCodeFiles" and listed_paths(raw,e["args"].get("app_name"))})
    prior={action_key(e["tool"],e["args"]) for e in ledger.entries}
    offers={}
    for target in targets:
        if app is not None and app!=target:
            continue
        binding,_=app_binding(ledger,target)
        if (binding.verdict!="supported" or ledger_source_scope(ledger,target)["status"]!="all_listed_sources_observed"
                or effect_context(ledger,target)["status"]!="no_positive_scoped_effect"):
            continue
        # Query the observed request entry first. Only if already attempted,
        # inspect the candidate's own upstream/downstream view. Never guess
        # intermediate identities or repeat unavailable/failed responses.
        foreign=[entry for entry in entries if entry!=target]
        if not foreign:
            continue
        fresh=[entry for entry in foreign if action_key("GetServiceDependencies",{"service_name":entry}) not in prior]
        for entry in fresh:
            args={"service_name":entry}
            offers.setdefault(action_key("GetServiceDependencies",args),check("GetServiceDependencies",args,ref,
                "The observed request entry's topology may connect its abnormality to the investigated application.",
                "Topology or an unavailable return alone cannot establish fault propagation."))
        if not fresh:
            args={"service_name":target}
            key=action_key("GetServiceDependencies",args)
            if key not in prior:
                offers.setdefault(key,check("GetServiceDependencies",args,min(binding.positive),
                    "The independently bound application's dependency view may contextualize an observed request failure.",
                    "A missing or unrelated dependency does not refute the proposed mechanism."))
    return [offers[k] for k in sorted(offers)]
