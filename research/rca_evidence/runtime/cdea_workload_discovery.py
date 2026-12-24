"""Observation-anchored workload discovery for Advisor, not causal evidence.

A named Service or an aggregate alert with a matching scoped Deployment
is a read-target hypothesis. Only actual Pod/ReplicaSet/Deployment reads
establish workload identity under the original validator. No future
cache inspection or inference of alert namespace from an alert name.
"""
import re

from asrs_performance import performance_context
from asrs_scheduling import observed_rows, descriptions, same_read
from asrs_workload import discover_pod_checks, bound_pod, app_pods
from cdea_actions import Check, select_check, validated_arguments
from observation_helpers import service_arguments, named, resource_type, rows as table_rows, RESOURCE_NAME

PERFORMANCE_CONTEXT_KINDS=frozenset({
    "cpu_throttling_summary","service_cpu_rate","service_latency",
    "traffic_rate_drop","tcp_retransmission","request_rate_drop","success_rate_drop"
})


def defer_performance_identity(candidate,info):
    """A B-only read is not automatically useful for mechanism comparison.

    Keep all diagnostic hypotheses; defer only autonomous identity reads
    where the current validator declares no M/L path and has no positive
    local comparison input that binding would unlock.
    """
    return (candidate.scope=="snapshot"
            and info.get("validator")=="snapshot_performance_context"
            and candidate.identity.partition("@")[2].startswith("app/")
            and candidate.conditions["B"]=="unknown"
            and not any(v in {"conflict","refuted"} for v in candidate.conditions.values())
            and all(candidate.conditions[k]=="unknown" and
                    info.get("native_condition_limits",{}).get(k)=="no_validated_native_path"
                    for k in "ML")
            and set(info.get("next_check_obligations",()))<={"B"}
            and not info.get("semantic_source_checks")
            and not info.get("mechanism_indication",{}).get("latency_increases"))


def aggregate_only_discovery_targets(evaluated):
    """Defer speculative performance workload discovery only.

    Do not expand every anomalous service into a workload investigation
    without a current mechanism-specific evidence path. An actionable
    same-app performance hypothesis takes precedence over deferred ones.
    Explicit service discovery and independent validator tests remain.
    """
    groups={}
    for c,info in evaluated:
        if (c.scope=="snapshot" and info.get("validator")=="snapshot_performance_context"
                and "@app/" in c.identity):
            groups.setdefault(c.identity.split("@app/",1)[1],[]).append((c,info))
    deferred=set()
    for app,rows in groups.items():
        if any(c.conditions["B"]=="supported"
               and info.get("mechanism_indication",{}).get("status")==
                    "aggregate_mechanism_observed_not_candidate_verified"
               and all(c.conditions[k]=="unknown" and
                       info.get("native_condition_limits",{}).get(k)=="no_validated_native_path"
                       for k in "ML")
               and not any(v in {"conflict","refuted"} for v in c.conditions.values())
               for c,info in rows):
            deferred.add(app)
        elif all(defer_performance_identity(c,info) or
                 (c.conditions["B"]=="supported" and
                  all(c.conditions[k]=="unknown" and
                      info.get("native_condition_limits",{}).get(k)=="no_validated_native_path"
                      for k in "ML") and not any(v in {"conflict","refuted"} for v in c.conditions.values())
                  and not info.get("semantic_source_checks"))
                 for c,info in rows):
            deferred.add(app)
    return deferred


def workload_discovery(ledger,registry,remaining,*,deferred_performance_targets=()):
    rows=observed_rows(ledger)
    ns=ledger.namespace
    result={}
    service_names={e["args"].get("name") for e,raw in rows
        if e["tool"]=="DescribeResource" and e["args"].get("namespace")==ns
        and service_arguments(e["args"]).get("resource_type") == "services"
        and named(raw,ns,e["args"].get("name"))}
    for app in sorted(n for n in service_names if isinstance(n,str) and re.fullmatch(RESOURCE_NAME,n)):
        service_reads=[(e["step"],raw) for e,raw in rows if e["tool"]=="DescribeResource"
            and service_arguments(e["args"]).get("resource_type") == "services"
            and e["args"].get("namespace")==ns and e["args"].get("name")==app]
        ref,raw=same_read(service_reads)
        if raw is None or app_pods(ledger,app,state="Running"):
            continue
        info={}
        discover_pod_checks(ledger,app,info)
        offers = info.get("graded_binding_next_checks", ())
        additional_refs = ()
        if not offers:
            # Only this CDEA Service discovery path can revive a query target.
            from cdea_pod_inventory_views import congruent_pod_check
            item, additional_refs = congruent_pod_check(ledger, app)
            if item is not None:
                offers = (item,)
        for offer in offers:
            _,allowed=select_check([offer],ledger,registry)
            if not allowed:
                continue
            args=validated_arguments(offer["tool"],offer["arguments"],registry,ns)
            if args is not None:
                check=Check("service_workload_discovery",offer["tool"],args)
                result.setdefault(check.signature,(check,set()))[1].update((ref, offer["basis"], *additional_refs))

    context=performance_context(ledger)
    if context["status"]!="observed_aggregate" or context["source_conflicts"]:
        return [result[k] for k in sorted(result)]
    scoped={}
    for entry,raw in rows:
        args=entry["args"]
        if args.get("namespace")!=ns or resource_type(args)!="deployments":
            continue
        if entry["tool"]=="GetResources" and not args.get("name") and not args.get("label_selector"):
            for app in table_rows(raw,["NAME","READY"]):
                scoped.setdefault(app,set()).add(entry["step"])
        elif entry["tool"]=="DescribeResource" and named(raw,ns,args.get("name")):
            scoped.setdefault(args.get("name"),set()).add(entry["step"])
    targets={r["target"][4:] for r in context["rows"] if r["target"].startswith("app/")
             and PERFORMANCE_CONTEXT_KINDS.intersection(r["categories"])}
    for app in sorted((targets & scoped.keys())-set(deferred_performance_targets)):
        # A name coincidence is a scoped discovery anchor, not proof of
        # alert ownership, measurement window, or Pod-level attribution.
        deps=descriptions(rows,ns,"deployments",app,ledger=ledger)
        if deps and (same_read(deps)[1] is None or not named(same_read(deps)[1],ns,app)):
            continue
        names=app_pods(ledger,app,state="Running")
        info={}
        if not names:
            discover_pod_checks(ledger,app,info)
            offers=info.get("graded_binding_next_checks",())
        elif len(names)==1:
            bound_pod(ledger,app,names[0],rows,info)
            offers=info.get("next_checks",())
        else:
            continue
        for offer in offers:
            _,allowed=select_check([offer],ledger,registry)
            if not allowed:
                continue
            args=validated_arguments(offer["tool"],offer["arguments"],registry,ns)
            if args is not None:
                check=Check("performance_workload_discovery",offer["tool"],args)
                result.setdefault(check.signature,(check,set()))[1].update(
                    {context["source_ref"],offer["basis"]}|scoped[app])
    return [result[k] for k in sorted(result)]
