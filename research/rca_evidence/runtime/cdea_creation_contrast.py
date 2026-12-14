"""CDEA closed acquisition path for a strictly scoped displayed chronology.

A local quota rejection and an explicitly older account rejection can
coexist. Only existing validators establish candidate evidence. Follow
their same-scope offers, one re-planned observation at a time, without
comparing timestamps across source views or deciding acceptance.
"""
from dataclasses import replace
from asrs_creation_certificate import rejection
from asrs_relations import historical_creation_pattern, historical_creation_relation
from asrs_snapshot import creation_view
from cdea_actions import validated_arguments
from cdea_candidate_sets import usable_refs
from observation_helpers import resource_type

TRIGGER="scoped_creation_contrast_continuation"
KEY="captured_creation_time_contrast"


def _active_pairs(ledger,evaluated):
    if getattr(ledger,"state",{}).get("conflicts"):
        return []
    observed=usable_refs(ledger)
    result=[]
    for candidate,details in evaluated:
        if candidate.conditions["X"]=="conflict" or details.get("validator")!="snapshot_quota":
            continue
        for rival,other in evaluated:
            if rival.conditions["X"]=="conflict":
                continue
            pattern=historical_creation_pattern(candidate,details,rival,other)
            if not pattern:
                continue
            refs=set(pattern["refs"])|candidate.binding.positive|rival.binding.positive
            scope=tuple(details["competition_scope_key"])
            if len(scope)!=4 or scope[:2]!=("creation",ledger.namespace) or not refs<=observed:
                continue
            result.append((candidate,details,rival,other,pattern,refs,scope))
    return result


def _stage(ledger, pair):
    c,d,r,rd,pattern,refs,scope=pair
    ns=ledger.namespace
    offers=d.get("graded_creation_certificate_next_checks",())
    if len(offers)!=1:
        return None
    offer,=offers
    args=offer["arguments"]
    if args.get("namespace")!=ns or offer["basis"] not in usable_refs(ledger):
        return None
    kind=resource_type(args)
    # The old blocker is only comparable against exact capture-time
    # identity. Never refresh a failed or differently scoped account read.
    if kind in {"serviceaccount","serviceaccounts","sa"}:
        if (offer["tool"]!="DescribeResource" or args.get("name")!=d.get("configured_account")
                or rd.get("current_context",{}).get("configured_account_present_refs")):
            return None
        return "account_identity",offer,refs
    if kind not in {"resourcequota","resourcequotas"}:
        return None
    related=historical_creation_relation(c,d,r,rd)
    if not related:
        return None
    # Put exact positive account opposition in every later read's basis.
    # The creation-certificate validator itself refuses non-exact
    # identity; this also rejects unreadable/foreign account evidence.
    account_refs={e["step"] for e in ledger.entries if
        e["tool"]=="DescribeResource" and e["args"].get("namespace")==ns
        and resource_type(e["args"]) in {"serviceaccount","serviceaccounts","sa"}
        and e["args"].get("name")==d["configured_account"]}
    if not account_refs or not account_refs<=set(related["refs"]) or not account_refs<=usable_refs(ledger):
        return None
    quota=d.get("quota_capture_context",{})
    if (offer["tool"]=="GetResources" and quota.get("state")=="inventory_unavailable"
            and not args.get("name") and not args.get("label_selector")):
        return "current_quota_inventory",offer,refs|account_refs
    if offer["tool"]!="DescribeResource" or quota.get("state")!="details_required":
        return None
    workload=creation_view(ledger,workload=scope[2])
    if "replica" not in workload or workload["replica"].id not in pattern["refs"]:
        return None
    events=d["recorded_rejections"]
    lines=workload["readout"]["failed_create"]
    if len(lines)!=len(events):
        return None
    cause=c.identity.partition("@")[0]
    witnesses=[rejection(line,cause) for line,e in zip(lines,events,strict=True)
               if not e["definitely_older_than_an_observed_rejection"]]
    if not witnesses or any(w is None or w!=witnesses[0] for w in witnesses):
        return None
    name=witnesses[0]["quota"]
    if quota.get("quota_names")!=[name] or args.get("name")!=name:
        return None
    return "current_named_quota",offer,refs|account_refs|set(quota["refs"])


def next_stage(engine, receipt):
    ledger=engine.ledger
    if (not receipt or not ledger.entries or receipt!=ledger.entries[-1]
            or receipt["step"] not in usable_refs(ledger)):
        return None
    pairs=_active_pairs(ledger,engine._evaluated_local())
    if len(pairs)!=1:
        return None
    pair,=pairs
    stage=_stage(ledger,pair)
    if stage is None:
        return None
    name,offer,refs=stage
    args=receipt["args"]
    ns=ledger.namespace
    if args.get("namespace")!=ns:
        return None
    kind=resource_type(args)
    if name=="account_identity":
        if receipt["tool"]!="DescribeResource" or kind not in {"replicaset","replicasets","rs"} or receipt["step"] not in pair[4]["refs"]:
            return None
    elif name=="current_quota_inventory":
        if (receipt["tool"]!="DescribeResource" or kind not in {"serviceaccount","serviceaccounts","sa"}
                or receipt["step"] not in pair[3]["current_context"]["configured_account_present_refs"]
                or args.get("name")!=pair[1]["configured_account"]):
            return None
    elif name=="current_named_quota":
        if (receipt["tool"]!="GetResources" or kind not in {"resourcequota","resourcequotas"}
                or receipt["step"]!=offer["basis"] or args.get("name") or args.get("label_selector")):
            return None
    else:
        return None
    return pair[6],name,offer,tuple(sorted(refs|{receipt["step"]}))


def readmit(engine, planned, expected, after):
    if not planned or len(planned[1])!=1 or next_stage(engine,after)!=expected:
        return None
    scope,stage,offer,basis=expected
    check,=planned[1]
    args=validated_arguments(offer["tool"],offer["arguments"],engine.registry,scope[1])
    if (args is None or check.tool!=offer["tool"] or check.arguments!=args
            or not set(check.evidence_refs)<=usable_refs(engine.ledger)
            or not any(g=={check.signature} for _,g in check.read_groups)
            or engine.proactive_dependency_plan(planned) is not None):
        return None
    full=tuple(sorted(set(basis)|set(check.evidence_refs)))
    return planned[0],[replace(check,evidence_refs=full)],list(full)


def finish(engine, read, remaining_models):
    if not hasattr(engine.ledger,"semantic_evaluated"):
        return
    for _ in ("account_identity","current_quota_inventory","current_named_quota"):
        if not read or read.get("status")!="read":
            return
        receipt=read.get("receipt")
        expected=next_stage(engine,receipt)
        if not expected:
            return
        scope,stage,_,basis=expected
        record=dict(source_step=engine.last_native_ref,trigger=TRIGGER,
                    prerequisite_receipt=receipt["step"],creation_basis_refs=list(basis),
                    next_context=stage,comparison="captured_controller_time_not_attempt_completeness",
                    status="no_admitted_read",read=None)
        engine.records.append(record)
        read=engine._acquire(record,remaining_models,recovery=False,
                             creation_input=(expected,receipt))


def _report(ledger,pair,observed):
    c,d,r,rd,pattern,refs,scope=pair
    relation=historical_creation_relation(c,d,r,rd)
    if relation:
        refs|=set(relation["refs"])
    certificate=d.get("creation_certificate_context",{})
    if certificate:
        refs|=set(certificate["quota_refs"])|set(certificate["account_refs"])
    if not refs<=observed:
        return None
    report=dict(scope=scope, older_observed_mechanism=r.identity,
                newer_observed_rejection=c.identity,
                older_last_displayed_age_seconds=pattern["older_age_intervals"],
                newer_last_displayed_age_seconds=pattern["recent_age_intervals"],
                account_observed_at_capture=bool(relation),
                current_displayed_quota_matches_rejection=bool(certificate),
                refs=sorted(refs),limits=["displayed_last_occurrences_only_not_attempt_order",
                    "neither_capture_proves_account_state_at_another_attempt",
                    "captured_local_replica_shortfall_only_not_global_exclusion"])
    if certificate:
        report["captured_quota_signature"]=certificate["signature"]
    return report


def project(ledger,recent,*,visible_refs=None):
    """Preserve the legacy single ready comparison when it is visible."""
    pairs=_active_pairs(ledger,ledger.evaluated)
    if len(pairs)!=1:
        return None
    observed=usable_refs(ledger)
    if visible_refs is not None:
        observed &= set(visible_refs)
    report=_report(ledger,pairs[0],observed)
    if report and set(report["refs"]) & {a["ref"] for a in recent}:
        return report
    return None


def local_chain_deltas(ledger, visible_refs, recent, delivered, *, limit=4):
    """Report complete current proof gains independently per scoped chain.

    A missing or ambiguous projection is not a refutation or withdrawal.
    Delivery requires visibility of the *whole* validated chain, not just
    its last receipt. A changed node in a chain is not in itself a new
    proof; equivalent conclusions are deduplicated independently of raw
    receipt IDs. Never use this view as authority for ranking or stopping.
    """
    import json
    visible=set(visible_refs) & usable_refs(ledger)
    fresh={a["ref"] for a in recent if a["status"]=="observed"
           and a["effect"]["outcome"] not in {"repeat","unavailable"}}
    if not fresh:
        return []
    rows={}
    for pair in _active_pairs(ledger,ledger.evaluated):
        report=_report(ledger,pair,visible)
        if not (report and report["account_observed_at_capture"]
                and report["current_displayed_quota_matches_rejection"]):
            continue
        support=set(report["refs"])
        if not support & fresh:
            continue
        identity=json.dumps([report[k] for k in (
            "scope","older_observed_mechanism","newer_observed_rejection",
            "captured_quota_signature","older_last_displayed_age_seconds",
            "newer_last_displayed_age_seconds")],sort_keys=True,separators=(",",":"))
        if identity not in delivered:
            rows.setdefault(identity,dict(scope=report["scope"],candidate=report["newer_observed_rejection"],
                compared_with=report["older_observed_mechanism"],proof_refs=sorted(support),
                new_basis_refs=sorted(support & fresh),
                extent="captured_local_comparison_not_historical_attempt_or_global_exclusion",
                stop_or_rank_authority=False))
    emitted=sorted(rows.items())[:limit]
    delivered.update(key for key,_ in emitted)
    return [row for _,row in emitted]
