"""Unified snapshot evidence state, derived from admitted findings and plans.

Logic and acquisition are orthogonal. A current batch is not a verified
condition or a guarantee of a complete future path. No cache keys, labels,
model confidence or probabilities are consulted. Scope is the validator's
claimed observation domain, not necessarily the complete incident.
"""
from enum import Enum


class Acquisition(str, Enum):
    CONFLICT = "conflict"
    REFUTED = "refuted"
    ACQUIRED = "acquired"
    CURRENT_BATCH_REACHABLE = "current_batch_reachable"
    BUDGET_BLOCKED = "budget_blocked"
    JOINT_BUDGET_BLOCKED = "joint_budget_blocked"
    NO_ADMITTED_BATCH = "no_admitted_batch"
    DEPENDENCY_DISCOVERY = "dependency_discovery"
    NO_VALIDATED_OFFER = "no_validated_offer"
    NO_VALIDATED_NATIVE_PATH = "no_validated_native_path"
    COMPETITION_PENDING = "competition_pending"
    NOT_ASSESSED = "not_assessed"


def acquisition(candidate, info, plan, model_remaining):
    conditions = candidate.conditions
    if "conflict" in conditions.values():
        return Acquisition.CONFLICT
    if "refuted" in conditions.values():
        return Acquisition.REFUTED
    if all(v == "supported" for v in conditions.values()):
        return Acquisition.ACQUIRED
    groups = [g for g in plan.get("candidate_read_sets", ())
              if g["candidate"] == candidate.identity]
    if not groups:
        if all(conditions[k] == "supported" for k in "BML"):
            return Acquisition.COMPETITION_PENDING
        if info.get("next_checks") or info.get("graded_binding_next_checks"):
            return Acquisition.NOT_ASSESSED
        return Acquisition.NO_VALIDATED_OFFER
    if not any(g["nominal_reads_to_current_batch"] is not None for g in groups):
        return Acquisition.NO_ADMITTED_BATCH
    if not any(g["within_budget"] for g in groups) or model_remaining < 2:
        return Acquisition.BUDGET_BLOCKED
    batches = [b for b in plan.get("distinct_read_batches", ())
               if candidate.identity in b["candidates"]]
    if not any(b.get("jointly_admitted_reads") for b in batches):
        return Acquisition.JOINT_BUDGET_BLOCKED
    if all(g["read_scope"] == "identity_discovery" for g in groups):
        return Acquisition.DEPENDENCY_DISCOVERY
    return Acquisition.CURRENT_BATCH_REACHABLE


def obligation_state(candidate, info, plan, model_remaining):
    """Per-condition current-test status, never a full-path prediction.

    A shared batch can test several declared conditions without satisfying
    any of them. An untagged offer cannot be assigned by its tool name.
    A local discrimination read is NOT a global X test.
    """
    groups = [g for g in plan.get("candidate_read_sets", ())
              if g["candidate"] == candidate.identity]
    batches = [b for b in plan.get("distinct_read_batches", ())
               if candidate.identity in b["candidates"]]
    admitted = set().union(*(set(b.get("jointly_admitted_reads", ())) for b in batches))
    # A reservation or a special certificate plan may further restrict the
    # actual action pool after the joint feasibility calculation.
    if "pool" in plan:
        admitted &= {a["signature"] for a in plan["pool"] if not a.get("already_attempted")}
    local = plan.get("local_discrimination_read", {})
    obligations = {}
    for k, verdict in candidate.conditions.items():
        targets = [g for g in groups if k in g.get("condition_targets", ())]
        if verdict != "unknown":
            status = {"supported":Acquisition.ACQUIRED,"refuted":Acquisition.REFUTED,
                      "conflict":Acquisition.CONFLICT}[verdict]
        elif k == "X":
            status = Acquisition.COMPETITION_PENDING
        elif not targets:
            if info.get("native_condition_limits",{}).get(k)=="no_validated_native_path":
                status=Acquisition.NO_VALIDATED_NATIVE_PATH
            else:
                status = (Acquisition.NOT_ASSESSED if groups or info.get("next_checks")
                          or info.get("graded_binding_next_checks") else Acquisition.NO_VALIDATED_OFFER)
        elif not any(g["nominal_reads_to_current_batch"] is not None for g in targets):
            status = Acquisition.NO_ADMITTED_BATCH
        elif model_remaining < 2 or not any(g["within_budget"] for g in targets):
            status = Acquisition.BUDGET_BLOCKED
        else:
            feasible = []
            for g in targets:
                keys = set(g.get("read_signatures", ()))
                fits = keys <= admitted if g.get("required_together") else bool(keys & admitted)
                if keys and fits and g["within_budget"]:
                    feasible.append(g)
            if not feasible:
                status = Acquisition.JOINT_BUDGET_BLOCKED
            elif all(g["read_scope"]=="identity_discovery" for g in feasible):
                status = Acquisition.DEPENDENCY_DISCOVERY
            else:
                status = Acquisition.CURRENT_BATCH_REACHABLE
        obligations[k] = {"acquisition":status.value,"declared_batch_count":len(targets)}
    return {"conditions":obligations,
            "local_discrimination_read":bool(local.get("candidate")==candidate.identity and plan.get("selected")
                                             and model_remaining >= 2),
            "scope":"current_declared_tests_not_complete_dependency_paths"}


def snapshot_state(evaluated, plan, *, tool_remaining, model_remaining):
    """Keep per-condition proof references separate from batch-level reachability.

    Existing validators propose batches, not condition-specific dependency
    graphs. Do not assign a read to a specific B/M/L/X obligation unless a
    validator has established that relation.
    """
    if min(tool_remaining, model_remaining) < 0:
        raise ValueError("remaining budgets must be nonnegative")
    rows = []
    for candidate, info in evaluated:
        findings = (candidate.binding,candidate.mechanism,candidate.linkage,candidate.exclusion)
        rows.append({"candidate":candidate.identity,"scope":candidate.scope,
            "scope_key":info.get("competition_scope_key"),
            "validator":info.get("validator","uncovered"),
            "source":info.get("candidate_source"),
            "conditions":{k:{"verdict":f.verdict.value,"positive":sorted(f.positive),
                             "negative":sorted(f.negative),"source_conflicts":sorted(f.source_conflicts)}
                          for k,f in zip("BMLX",findings)},
            "acquisition":acquisition(candidate,info,plan,model_remaining).value,
            "obligations":obligation_state(candidate,info,plan,model_remaining),
            "coverage_limits":list(info.get("coverage_limits",()))})
    return {"scope":"current_observed_candidate_state_not_full_path_guarantee",
            "remaining":{"tools":tool_remaining,"models":model_remaining},
            "candidates":rows}
