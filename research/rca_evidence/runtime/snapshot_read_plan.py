"""Plan current validator-requested read sets across snapshot candidates.

Each slot is a current read-batch obligation, not a verified evidence
condition. Identical candidate read batches collapse; a shared canonical tool
call may discharge several distinct nominal slots.
The validator must be rerun after every actual observation. Future names that
are not yet observed are not predicted or admitted here.
"""
import json

from cdea import Action, Branch, Question, select
from cdea_actions import select_check, validated_arguments


def snapshot_read_plan(evaluated, proposed, ledger, registry, attempted, remaining, strategy):
    attempted = frozenset(attempted)
    groups, wires, outputs, branches = [], {}, {}, []
    distinct_batches = {}
    lead_reachable = False
    lead_reads, lead_minimum = set(), None
    lead_options = ()
    for candidate, info in evaluated:
        conditions = candidate.conditions
        unknown = [k for k in "BML" if conditions[k] == "unknown"]
        if candidate.scope != "snapshot" or not unknown or any(
                value in {"refuted", "conflict"} for value in conditions.values()):
            continue
        checks = info.get("next_checks", [])
        if not checks:
            continue
        together = bool(info.get("all_next_checks_required"))
        current, rejected = {}, 0
        for row in checks:
            # Validate each offer independently. Global deduplication before
            # admission would allow a rejected rival to inherit a valid anchor.
            _, admitted = select_check([row], ledger, registry)
            if not admitted:
                rejected += 1
                continue
            wire = admitted[0]
            args = validated_arguments(wire["tool"], wire["arguments"], registry, ledger.namespace)
            if args is None:
                rejected += 1
                continue
            key = json.dumps([wire["tool"], args], sort_keys=True)
            if key in attempted:
                rejected += 1
                continue
            current[key] = {"tool": wire["tool"], "arguments": args}
        complete = bool(current) and (not together or not rejected)
        count = len(current) if together else 1
        group = {"candidate": candidate.identity, "unknown_local_conditions": unknown,
                 "required_together": together, "offered": len(checks),
                 "admitted_distinct_reads": len(current), "rejected_offers": rejected,
                 "nominal_reads_to_current_batch": count if complete else None,
                 "within_budget": complete and count <= remaining,
                 "read_signatures": sorted(current)}
        groups.append(group)
        if not group["within_budget"]:
            continue
        if candidate.identity == proposed and group["within_budget"]:
            lead_reachable = True
            lead_reads, lead_minimum = set(current), count
            lead_options = (frozenset(current),) if together else tuple(frozenset({key}) for key in current)
        # Multiple hypotheses may ask for exactly the same read batch.
        # Collapse that batch before ranking so adding more cause labels
        # cannot inflate its priority without adding a distinct obligation.
        batch_key = json.dumps([together, sorted(current)], ensure_ascii=False)
        batch = distinct_batches.setdefault(batch_key, {"candidates": [], "reads": current, "together": together})
        batch["candidates"].append(candidate.identity)
    # A rival may fit the total budget in isolation yet be impossible to
    # finish without spending calls required by the lead. Count shared reads
    # once, and only expose a rival goal if at least one joint completion fits.
    budget_incompatible = []
    for batch_key, batch in sorted(distinct_batches.items()):
        options = ((frozenset(batch["reads"]),) if batch["together"] else
                   tuple(frozenset({key}) for key in batch["reads"]))
        costs = [(rival, min((len(lead | rival) for lead in lead_options), default=None))
                 for rival in options]
        joint = min((cost for _, cost in costs if cost is not None), default=None)
        batch["joint_minimum"] = joint
        compatible = set().union(*(option for option, cost in costs if cost is not None and cost <= remaining))
        batch["jointly_admitted_reads"] = sorted(compatible)
        if not compatible:
            budget_incompatible.append(batch_key)
            continue
        slots = set()
        for key, wire in batch["reads"].items():
            if key not in compatible:
                continue
            slot = json.dumps([batch_key, key], ensure_ascii=False)
            slots.add(slot)
            wires[key] = wire
            outputs.setdefault(key, set()).add(slot)
            if not batch["together"]:
                branches.append(Branch(batch_key, frozenset({slot}),
                                       "re-evaluate candidates sharing this requested read batch"))
        if batch["together"]:
            branches.append(Branch(batch_key, frozenset(slots),
                                   "re-evaluate candidates after all currently required reads"))
    # Do not initiate broad rival exploration when the lead's own current
    # batch is unachievable. This is a conservative experimental boundary,
    # not a claim that no alternative diagnosis can be found.
    reserve = lead_reachable and remaining == lead_minimum
    actions = [Action(key, frozenset(slots)) for key, slots in sorted(outputs.items())
               if not reserve or key in lead_reads] if lead_reachable else []
    question = Question("Re-evaluate current candidate-specific read obligations", tuple(branches))
    plan = select(question, set(), actions, attempted, remaining, strategy)
    plan.update(read_goal_scope="current_validator_batch_not_verified_condition",
                candidate_read_sets=groups, lead_batch_within_budget=lead_reachable,
                lead_batch_budget_reserved=reserve,
                distinct_read_batches=[{"candidates": sorted(batch["candidates"]),
                                        "reads": sorted(batch["reads"]), "required_together": batch["together"],
                                        "nominal_joint_calls_with_lead": batch["joint_minimum"],
                                        "jointly_admitted_reads": batch["jointly_admitted_reads"],
                                        "jointly_within_budget": batch["joint_minimum"] is not None and batch["joint_minimum"] <= remaining}
                                       for _, batch in sorted(distinct_batches.items())],
                budget_incompatible_batches=len(budget_incompatible),
                shared_read_actions=sum(len(slots) > 1 for key, slots in outputs.items()
                                        if not reserve or key in lead_reads),
                required_together=any(g["required_together"] for g in groups))
    if not lead_reachable:
        plan["scope_limit"] = "lead_current_read_batch_not_admitted_or_not_within_budget"
    return plan, wires.get(plan["selected"])
