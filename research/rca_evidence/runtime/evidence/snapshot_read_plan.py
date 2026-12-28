"""Plan current validator-requested read sets across snapshot candidates.

Each slot is a current read-batch obligation, not a verified evidence
condition. Identical candidate read batches collapse; a shared canonical tool
call may discharge several distinct nominal slots.
The validator must be rerun after every actual observation. Future names that
are not yet observed are not predicted or admitted here.
"""
import json

from cdea import Action, Branch, Question, select
from cdea_actions import condition_targets, select_check, validated_arguments


def snapshot_read_plan(evaluated, proposed, ledger, registry, attempted, remaining, strategy, *, investigate_competitors=False, include_material_rivals=False, include_capture_context=False, multi_candidate=False, include_semantic_sources=True, material_only=False):
    if strategy=="cdea":
        from cdea_service_parameters import resolve_inputs
        evaluated=[(c,resolve_inputs(ledger,c,info)) for c,info in evaluated]
    attempted = frozenset(attempted)
    groups, wires, outputs, branches = [], {}, {}, []
    distinct_batches = {}
    lead_reachable = False
    lead_options = ()
    competition = None
    competition_mode = False
    lead_row = next(((c,d) for c,d in evaluated if c.identity==proposed),None)
    if investigate_competitors:
        from asrs_competition_plan import competition_gaps
        competition = competition_gaps(evaluated, proposed, ledger, registry, attempted,
                                       include_material=include_material_rivals, include_capture_context=include_capture_context,
                                       material_only=material_only)
        competition_mode = competition["active"]
        if competition_mode:
            # The lead's local BML needs no more reads. This does not
            # establish X; it permits only scope-bound rival investigation.
            lead_reachable = True
            lead_options = (frozenset(),)
    for candidate, info in evaluated:
        conditions = candidate.conditions
        unknown = [k for k in "BML" if conditions[k] == "unknown"]
        if competition_mode and candidate.identity not in competition["eligible_rivals"]:
            continue
        # Early competition assessment is not full-X mode. Preserve lead
        # reads; only admit non-lead material
        # candidates with validated feasible current batches.
        if (competition and competition.get("partial_lead_assessment")
                and candidate.identity!=proposed
                and candidate.identity not in competition["eligible_rivals"]):
            continue
        early_rival = bool(competition and competition.get("partial_lead_assessment")
                           and candidate.identity != proposed)
        # Refuted X is not a refutation of the rival's own local mechanism.
        # The early material report already rejects X conflicts and local
        # refutations, so use the same BML read boundary as full competition.
        relevant_conditions = (conditions[k] for k in "BML") if competition_mode or early_rival else conditions.values()
        if candidate.scope != "snapshot" or not unknown or any(
                value in {"refuted", "conflict"} for value in relevant_conditions):
            continue
        if competition_mode:
            from asrs_competition_plan import rival_read_set
            checks, together, read_scope = rival_read_set(info, graded=include_material_rivals)
        else:
            checks, together, read_scope = info.get("next_checks", []), bool(info.get("all_next_checks_required")), "local_condition"
            if include_material_rivals and not checks and info.get("graded_binding_next_checks"):
                checks, together, read_scope = info["graded_binding_next_checks"], False, "identity_discovery"
            if (multi_candidate and include_semantic_sources and not checks and candidate.identity == proposed
                    and info.get("semantic_source_checks")):
                checks, together, read_scope = info["semantic_source_checks"], True, "semantic_review_input"
        if not checks:
            continue
        if multi_candidate:
            # The validator declares which conditions a batch may test.
            # Never infer a successful condition from a completed read.
            declared = (info.get("graded_binding_obligations", ()) if read_scope == "identity_discovery"
                        else condition_targets(info) if read_scope == "local_condition" else ())
            targets = [k for k in "BML" if k in declared and k in unknown]
            # A submitted lead can still request its own identity proof;
            # do not automatically sweep unrelated aggregate-only scopes
            # while recovering a different lead. Preserve material rivals.
            if (material_only and candidate.identity!=proposed
                    and not competition_mode and not early_rival
                    and set(targets)=={"B"}):
                from asrs_relations import assess_relation, Obligation
                from cdea_workload_discovery import defer_performance_identity
                blocking=(lead_row is not None and
                    assess_relation(*lead_row,candidate,info).obligation==Obligation.BLOCKING)
                if not blocking and defer_performance_identity(candidate,info):
                    continue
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
        group = {"candidate": candidate.identity, "unknown_local_conditions": unknown, "read_scope": read_scope,
                 "required_together": together, "offered": len(checks),
                 "admitted_distinct_reads": len(current), "rejected_offers": rejected,
                 "nominal_reads_to_current_batch": count if complete else None,
                 "batch_admitted": complete,
                 "read_signatures": sorted(current)}
        if multi_candidate:
            group["condition_targets"] = targets
        groups.append(group)
        if not complete:
            continue
        if candidate.identity == proposed:
            lead_reachable = True
            lead_options = (frozenset(current),) if together else tuple(frozenset({key}) for key in current)
        # Multiple hypotheses may ask for exactly the same read batch.
        # Collapse that batch before ranking so adding more cause labels
        # cannot inflate its priority without adding a distinct obligation.
        batch_key = json.dumps([together, sorted(current)], ensure_ascii=False)
        batch = distinct_batches.setdefault(batch_key, {"candidates": [], "reads": current, "together": together})
        batch["candidates"].append(candidate.identity)
        if multi_candidate:
            batch.setdefault("condition_targets",set()).update(targets)
            if info.get("read_goal_kind")=="local_link_test" and read_scope=="local_condition":
                batch["decision_test"]=True
            # Context-only reads never establish competition exclusion.
            # Local rival tests can change an explicit competing attribution.
            if competition_mode and read_scope=="local_condition" and targets:
                batch["decision_test"]=True
            # Only independently admitted local tests of an actual blocking
            # rival receive explicit pairwise competition obligations.
            # Unknown cross-scope relevance is not proven discrimination.
            if lead_row and candidate.identity!=proposed and targets and read_scope=="local_condition":
                from asrs_relations import assess_relation, Obligation
                relation=assess_relation(*lead_row,candidate,info)
                if relation.obligation==Obligation.BLOCKING and relation.reason!="conflicting_evidence":
                    batch.setdefault("competition_targets",set()).add((proposed,candidate.identity))
    # Admission and dependencies determine the pool. Count shared reads
    # for the audit only: a larger batch never suppresses a discriminator.
    recovery_mode = bool(multi_candidate and not competition_mode and not lead_reachable)
    include_batches = lead_reachable or recovery_mode
    for batch_key, batch in sorted(distinct_batches.items()):
        options = ((frozenset(batch["reads"]),) if batch["together"] else
                   tuple(frozenset({key}) for key in batch["reads"]))
        batch["joint_minimum"] = min(
            (len(lead | rival) for lead in lead_options for rival in options), default=None)
        batch["jointly_admitted_reads"] = sorted(batch["reads"]) if include_batches else []
        if not include_batches:
            continue
        slots = set()
        for key, wire in batch["reads"].items():
            slot = json.dumps([batch_key, key], ensure_ascii=False)
            slots.add(slot)
            wires[key] = wire
            outputs.setdefault(key, set()).add(slot)
            if not batch["together"]:
                branches.append(Branch(batch_key, frozenset({slot}),
                                       "re-evaluate candidates sharing this requested read batch",
                                       bool(batch.get("decision_test")),frozenset(batch.get("condition_targets",())),
                                       frozenset(batch.get("competition_targets",()))))
        if batch["together"]:
            branches.append(Branch(batch_key, frozenset(slots),
                                   "re-evaluate candidates after all currently required reads",
                                   bool(batch.get("decision_test")),frozenset(batch.get("condition_targets",())),
                                   frozenset(batch.get("competition_targets",()))))
    actions = [Action(key, frozenset(slots)) for key, slots in sorted(outputs.items())]
    question = Question("Re-evaluate current candidate-specific read obligations", tuple(branches))
    plan = select(question, set(), actions, attempted, None, strategy, quality_first=multi_candidate)
    plan.update(read_goal_scope="current_validator_batch_not_verified_condition",
                candidate_read_sets=groups, lead_batch_admitted=lead_reachable,
                distinct_read_batches=[{"candidates": sorted(batch["candidates"]),
                                        "reads": sorted(batch["reads"]), "required_together": batch["together"],
                                        "nominal_joint_calls_with_lead": batch["joint_minimum"],
                                        "jointly_admitted_reads": batch["jointly_admitted_reads"]}
                                       for _, batch in sorted(distinct_batches.items())],
                shared_read_actions=sum(len(slots) > 1 for slots in outputs.values()),
                required_together=any(g["required_together"] for g in groups))
    if competition is not None:
        plan["competition_gaps"] = competition
        if competition.get("partial_lead_assessment"):
            # Record whether the actual selected read tests a rival;
            # assessment alone is not a discrimination action.
            selected=plan.get("selected")
            candidates_for_read=sorted({g["candidate"] for g in groups
                if selected is not None and selected in g["read_signatures"]
                and g["batch_admitted"] and g["candidate"] in competition["eligible_rivals"]})
            plan["partial_lead_material_read"]={"selected":selected,
                "rival_candidates":candidates_for_read,
                "scope":"material_read_not_proof_or_global_exclusion"} if candidates_for_read else None
    if competition_mode:
        plan.update(read_goal_scope="known_rival_investigation_not_exclusion_proof",
                    lead_batch_admitted=False,
                    lead_local_bml_already_supported=True)
    if not lead_reachable:
        plan["scope_limit"] = "lead_current_read_batch_not_admitted"
    if multi_candidate:
        plan["planning_mode"] = "alternative_recovery" if recovery_mode else "lead_or_competition"
        if recovery_mode:
            plan["read_goal_scope"] = "reachable_alternative_batch_not_verified_condition"
            plan["scope_limit"] = "alternative_current_batch_only_not_full_path_guarantee"
            plan["alternative_reachable_batches"] = sum(bool(b["jointly_admitted_reads"])
                                                       for b in distinct_batches.values())
            for batch in plan["distinct_read_batches"]:
                batch["nominal_independent_calls"] = len(batch["reads"]) if batch["required_together"] else 1
    # The known component-state certificate has an additional positive
    # counterwitness obligation even after local B/M/L is established.
    # Do not search it when other local or material reads remain available.
    if include_material_rivals and competition_mode and plan["selected"] is None:
        from asrs_bounded import graded_decide
        from asrs_component_effect import component_certificate_read_plan
        current = graded_decide(evaluated, proposed=proposed, format_valid=True,
            competition=competition, observable=material_only)
        if current.get("terminal_status") == "provisionally_resolved":
            candidate, info = next((c, d) for c, d in evaluated if c.identity == proposed)
            extra, action = component_certificate_read_plan(ledger, candidate, info, registry,
                                                             attempted, None, strategy)
            if extra is not None:
                if action is not None:
                    if multi_candidate:
                        extra["local_discrimination_read"] = {"candidate":proposed,"kind":"component_state"}
                    return dict(plan, **extra), action
                plan["component_certificate_read"] = extra["component_certificate_read"] | {"reason": extra["reason"]}
            from asrs_creation_certificate import read_plan as creation_read_plan
            extra, action = creation_read_plan(ledger,candidate,info,registry,attempted,None,strategy)
            if extra is not None:
                if action is not None:
                    if multi_candidate:
                        extra["local_discrimination_read"] = {"candidate":proposed,"kind":"creation_context"}
                    return dict(plan, **extra), action
                plan["creation_certificate_read"] = extra["creation_certificate_read"] | {"reason":extra["reason"]}
    return plan, wires.get(plan["selected"])
