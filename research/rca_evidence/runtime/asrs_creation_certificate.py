"""Capture-scoped quota rejection discrimination with positive current witnesses.

A named admission rejection is corroborated by independently read quota
inventory/details and the configured account identity. It does not establish
same-attempt exclusion or a complete admission-plugin universe.
"""
import re
from decimal import Decimal, InvalidOperation
from observation_helpers import named
from asrs_scheduling import quantity, check

DOMAIN = "captured_quota_rejection_and_account_state"
ACCOUNT = "missing_service_account"
DIMENSIONS = {
    "namespace_cpu_quota_exceeded": {"cpu", "requests.cpu", "limits.cpu"},
    "namespace_memory_quota_exceeded": {"memory", "requests.memory", "limits.memory"},
    "namespace_pod_quota_exceeded": {"pods"},
}
QUOTAS = frozenset(DIMENSIONS)
ALL = QUOTAS | {ACCOUNT}
EVENT = re.compile(r'exceeded quota: ([a-z0-9][-a-z0-9.]*), requested: ([a-z.]+)=([^,\s]+), used: ([a-z.]+)=([^,\s]+), limited: ([a-z.]+)=([^,\s]+)\s*$')


def value(raw, dimension):
    if not isinstance(raw, str):
        return None
    if dimension == "pods":
        return Decimal(raw) if re.fullmatch(r"\d+", raw) else None
    return quantity(raw, "cpu" if dimension.endswith("cpu") else "memory")


def rejection(line, cause):
    match = EVENT.search(line)
    if not match:
        return None
    quota, dim, requested, used_dim, used, hard_dim, hard = match.groups()
    if dim not in DIMENSIONS.get(cause, ()) or dim != used_dim or dim != hard_dim:
        return None
    vals = [value(v, dim) for v in (requested, used, hard)]
    if any(v is None or not v.is_finite() or v < 0 for v in vals):
        return None
    r, u, h = vals
    if r <= 0 or u + r <= h:
        return None
    return {"quota": quota, "dimension": dim, "requested": str(r.normalize()),
            "used": str(u.normalize()), "hard": str(h.normalize())}


def matching_inventory(signature, quota, cause):
    from asrs_predicates import exceeds_all_bounds
    if quota.get("state") != "cross_checked_displayed_inventory":
        return False
    dimensions = set(quota.get("dimensions", ()))
    values = quota.get("quota_values", {})
    if not dimensions or not dimensions <= DIMENSIONS[cause]:
        return False
    if dimensions != {dim for v in values.values() for dim in v}:
        return False
    dim = signature.get("dimension")
    if dim not in DIMENSIONS[cause] or not isinstance(signature.get("quota"),str):
        return False
    pair = values.get(signature["quota"], {}).get(dim)
    if not isinstance(pair, list) or len(pair) != 2:
        return False
    try:
        u, h = [value(v, dim) for v in pair]
        req = Decimal(signature["requested"])
        return (u is not None and h is not None and req.is_finite() and req > 0
                and u >= 0 and h >= 0 and u == Decimal(signature["used"])
                and h == Decimal(signature["hard"]) and exceeds_all_bounds(req, [h], used=u))
    except (InvalidOperation, TypeError, KeyError, ValueError):
        return False


def derive(ledger, cause, view, events, recent, account, info):
    """Generate a proof or scoped read offers; no ledger changes."""
    if (cause not in QUOTAS or not account or not view.get("shortfall")
            or info.get("locally_linked_mechanisms") != [cause]
            or not recent or any(e.get("mechanisms") != [cause] for e in recent)
            or any(not set(e.get("mechanisms", ())) <= {cause, ACCOUNT}
                   or not e.get("mechanisms") for e in events)):
        return
    older_account = [e for e in events if ACCOUNT in e.get("mechanisms", ())]
    if any(not e.get("definitely_older_than_an_observed_rejection") for e in older_account):
        return
    lines = view["readout"]["failed_create"]
    if len(lines) != len(events):
        return
    signatures = [rejection(line,cause) for line,e in zip(lines,events,strict=True)
                  if not e.get("definitely_older_than_an_observed_rejection")]
    if not signatures or any(s is None or s != signatures[0] for s in signatures):
        return
    sig = signatures[0]
    ns = ledger.namespace
    # Exact positive account detail, not a cache miss or an inventory omission.
    attempts = [(entry,step) for entry,step in zip(ledger.entries,ledger.steps,strict=True)
                if entry["tool"] == "DescribeResource"
                and entry["args"].get("namespace") == ns
                and entry["args"].get("resource_type") in {"serviceaccount","serviceaccounts","sa"}
                and entry["args"].get("name") == account]
    anchor = view["replica"].id
    binding = view["binding"].positive
    if not attempts:
        info["graded_creation_certificate_next_checks"] = [check("DescribeResource",
            {"resource_type":"serviceaccount","namespace":ns,"name":account},anchor,
            "The configured account has a positive exact identity observation at capture.",
            "The response does not establish the configured account identity at capture.")]
        return
    if not all(e["status"] == "observed" and isinstance(s.observation,str)
               and named(s.observation,ns,account) for e,s in attempts):
        return
    account_refs = {e["step"] for e,_ in attempts}
    quota = info.get("quota_capture_context", {})
    if quota.get("state") != "cross_checked_displayed_inventory":
        if quota.get("next_checks"):
            info["graded_creation_certificate_next_checks"] = quota["next_checks"]
            info["graded_creation_minimum_reads"] = 2 if quota.get("state") == "inventory_unavailable" else len(quota["next_checks"])
        return
    if not matching_inventory(sig, quota, cause):
        return
    quota_refs = set(quota.get("refs", ()))
    if not binding < quota_refs or not account_refs or account_refs & quota_refs:
        return
    refs = binding | quota_refs | account_refs
    info["creation_certificate_context"] = {"signature": sig, "account_refs": sorted(account_refs),
        "quota_refs": sorted(quota_refs), "older_account_events": bool(older_account)}
    witnesses = {r: {"predicate":"dimension_not_in_cross_checked_displayed_quota_inventory",
                     "refs":sorted(quota_refs)} for r in sorted(QUOTAS - {cause})}
    witnesses[ACCOUNT] = {"predicate":"configured_account_exact_identity_present_at_capture",
                         "refs":sorted(binding | account_refs)}
    info["bounded_discrimination"] = {"domain":DOMAIN,"coverage_refs":sorted(refs),
        "rival_counterwitnesses":witnesses,
        "limits":["captured_displayed_quota_and_account_state_only",
                  "historical_account_failure_retained_not_same_attempt_refutation",
                  "unobserved_admission_plugins_and_global_exclusion_unverified"]}


def read_plan(ledger,candidate,info,registry,attempted,remaining,strategy):
    """Only a fully admissible current batch, with discovery lower bound."""
    import json
    from cdea import Action, Branch, Question, select
    from cdea_actions import select_check, validated_arguments
    offers = info.get("graded_creation_certificate_next_checks", ())
    if (not offers or not all(candidate.conditions[k]=="supported" for k in "BML")
            or candidate.conditions["X"] != "unknown"):
        return None,None
    wires = {}
    for offer in offers:
        _, admitted = select_check([offer],ledger,registry)
        if not admitted:
            continue
        wire = admitted[0]
        args = validated_arguments(wire["tool"],wire["arguments"],registry,ledger.namespace)
        if args is None:
            continue
        key = json.dumps([wire["tool"],args],sort_keys=True)
        if key not in attempted:
            wires[key] = {"tool":wire["tool"],"arguments":args}
    minimum = info.get("graded_creation_minimum_reads",len(offers))
    actions = [Action(k,frozenset({k})) for k in sorted(wires)] if len(wires)==len(offers) and remaining>=minimum else []
    plan = select(Question("Read current independent quota or account certificate witnesses",
        (Branch("creation_discrimination",frozenset(wires),"Re-evaluate captured admission predicates",True),)),
        set(),actions,attempted,remaining,strategy)
    plan["creation_certificate_read"] = {"offered":len(offers),"admitted":len(wires),"minimum_reads":minimum}
    plan["read_goal_scope"] = "bounded_creation_certificate_batch_not_verified_condition"
    return plan,wires.get(plan["selected"])
