"""Staged native-read acquisition probe on already exposed development cases.

Seed observations are selected by enumeration of recorded cache query keys.
Every follow-up uses the real native tool registry and the production planner.
This is not an autonomous Agent run, a cost comparison, or an accuracy test.
No model requests or ground-truth labels are used.
"""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

from benchmark_evidence_audit import ROOT, parsed_queries, RESOURCE_KINDS
from snapshot_read_plan import snapshot_read_plan
from run_development import load_cohort
from acquisition_trace import decision_counts


def append(ledger, registry, wire):
    tool, args = wire["tool"], wire["arguments"]
    try:
        raw = registry[tool]._run(**args)
        error = None
    except (ValueError, TypeError, KeyError) as exc:
        raw, error = "", type(exc).__name__
    if not isinstance(raw, str):
        raw = json.dumps(raw, ensure_ascii=False)
    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1, action_type="tool", action_name=tool,
                                  action_input=args, observation=raw, error=error))


def plan_shape(plan):
    """Classify the actual selectable pool, not merely offered read batches."""
    feasible = [row["calls"] for row in plan["nominal_plans"] if row["calls"] is not None]
    if not feasible:
        return "no_feasible_action"
    if len(feasible) == 1:
        return "single_feasible_action"
    if len(set(feasible)) > 1:
        return "multiple_distances"
    if feasible[0] == 1:
        return "all_one_call"
    return "equal_multicall_distance"


def paired_summary(records):
    """Pair policies on identical case, candidate and initial budget."""
    pairs = {}
    for row in records:
        key = (row["case"], row["candidate"], row["budget"])
        arms = pairs.setdefault(key, {})
        if row["strategy"] in arms:
            raise ValueError("Duplicate staged probe policy arm")
        arms[row["strategy"]] = row
    counts = Counter()
    by_budget = {}
    for (_, _, budget), arms in pairs.items():
        if set(arms) != {"cdea", "direct_fill"}:
            raise ValueError("Incomplete staged probe policy pair")
        a, b = arms["cdea"], arms["direct_fill"]
        group = by_budget.setdefault(budget, Counter())
        flags = {
            "pairs": True,
            "different_action_sequence": [r["action"] for r in a["executed"]] != [r["action"] for r in b["executed"]],
            "different_final_conditions": a["final_conditions"] != b["final_conditions"],
            "cdea_fewer_followups": len(a["executed"]) < len(b["executed"]),
            "direct_fill_fewer_followups": len(b["executed"]) < len(a["executed"]),
            "both_no_followups": not a["executed"] and not b["executed"],
        }
        for name, flag in flags.items():
            counts[name] += int(flag)
            group[name] += int(flag)
    return {"counts": dict(counts), "by_budget": {str(k): dict(v) for k, v in sorted(by_budget.items())},
            "scope": "paired_seeded_snapshot_trajectories_not_autonomous_agent_effect"}


def competition_followup_probe(initial, proposed, registry, runtime, rules, strategy, budget=2, *, graded=False, capture_audit=False):
    """Independent extra-budget probe, not part of the paired Advisor cost."""
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    ledger = EvidenceLedger(initial.namespace)
    for step in initial.steps:
        ledger.append(step)
    attempted, reads, plans = set(), [], []
    while True:
        evaluated = evaluate_snapshot_candidates(ledger, [], runtime.component, rules)
        plan, wire = snapshot_read_plan(evaluated, proposed, ledger, registry, attempted,
                                        budget-len(reads), strategy, investigate_competitors=True,
                                        include_material_rivals=graded, include_capture_context=capture_audit)
        plans.append(plan)
        if graded:
            from asrs_bounded import graded_decide
            gate = graded_decide(evaluated, proposed=proposed, format_valid=True,
                remaining_tools=budget-len(reads), remaining_models=2, next_action=wire,
                next_action_model_cost=2, competition=plan.get("competition_gaps"))
            if gate["decision"] != "continue":
                break
        if not (plan.get("competition_gaps") or {}).get("active") or wire is None:
            break
        if len(reads) >= budget:
            break
        attempted.add(plan["selected"])
        append(ledger, registry, wire)
        reads.append({"action": wire, "status": ledger.entries[-1]["status"]})
    return {"proposed": proposed, "extra_budget": budget, "reads": reads,
            "execution_limit": wire if wire and len(reads) >= budget else None,
            "policy": "graded_capture_audit" if capture_audit else "graded_bounded" if graded else "strict",
            "terminal_status": gate.get("terminal_status") if graded else None,
            "initial_gap": plans[0]["competition_gaps"] if plans else None,
            "final_gap": plans[-1]["competition_gaps"] if plans else None,
            "final_conditions": {c.identity: {k: v.value for k, v in c.conditions.items()}
                                 for c, _ in evaluated}}


def condition_checkpoint(evaluated, calls):
    """Actual validator state at a read prefix, not nominal branch readiness."""
    conditions = {c.identity: {k: v.value for k, v in c.conditions.items()} for c, _ in evaluated}
    local = sorted(key for key, values in conditions.items()
                   if all(values[k] == "supported" for k in "BML"))
    return {"calls": calls, "local_bml": local, "conditions": conditions}


def advisor_probe(initial_ledger, registry, runtime, rules, case, budgets):
    """Exercise actual Advisor discovery and selection after each native read.

    Starts from the same exposed oracle seed; no model or ground truth.
    Uses the common base Advisor, not an autonomous diagnostic conversation.
    """
    from advisor_plan import validator_advice
    from cdea_advisor import CDEAAdvisor
    from cdea import advice_decision
    from asrs_snapshot import evaluate_snapshot_candidates
    from asrs_competition_plan import competition_gaps

    records = []
    with validator_advice(runtime.component, rules):
        for budget in budgets:
            for strategy in ("cdea", "direct_fill"):
                ledger, executed, plans = initial_ledger(), [], []
                tools = SimpleNamespace(remaining=budget)
                advisor = CDEAAdvisor(None, registry, tools)
                checkpoints = [condition_checkpoint(evaluate_snapshot_candidates(ledger, [], runtime.component, rules), 0)]
                while True:
                    tools.remaining = budget - len(executed)
                    state = SimpleNamespace(metadata={"namespace": ledger.namespace},
                                            history=ledger.steps, current_step=len(ledger.steps))
                    question, checks, _ = advisor.choices(state)
                    plan = advice_decision(question, checks, None, strategy)
                    plans.append(plan)
                    if plan["selected"] is None:
                        break
                    check = next(c for c in checks if c.signature == plan["selected"])
                    wire = {"tool": check.tool, "arguments": check.arguments}
                    if len(executed) >= budget:
                        break
                    append(ledger, registry, wire)
                    executed.append({"action": wire, "status": ledger.entries[-1]["status"]})
                    checkpoints.append(condition_checkpoint(evaluate_snapshot_candidates(ledger, [], runtime.component, rules), len(executed)))
                    if len(executed) > budget:
                        raise ValueError("Advisor exceeded declared follow-up budget")
                final = evaluate_snapshot_candidates(ledger, [], runtime.component, rules)
                gaps = [competition_gaps(final, c.identity, ledger, registry, (), budget-len(executed))
                        for c, _ in final if all(c.conditions[k] == "supported" for k in "BML")
                        and c.conditions["X"] == "unknown"]
                records.append({"case": case, "candidate": "advisor", "budget": budget, "strategy": strategy,
                                "execution_limit": plans[-1]["selected"] if len(executed) >= budget else None,
                                "executed": executed, "decisions": decision_counts(plans),
                                "plan_shapes": dict(Counter(plan_shape(p) for p in plans)),
                                "validator_batch_plans": sum("read_goal_scope" in p for p in plans),
                                "competition_gaps": gaps,
                                "condition_checkpoints": checkpoints,
                                "local_link_priority": {
                                    "plans_with_feasible_test": sum(bool(p.get("local_link_test_priority", {}).get("nominal_costs")) for p in plans),
                                    "plans_with_changed_cdea_selection": sum(bool(p.get("local_link_test_priority", {}).get("priority_changed_selection")) for p in plans),
                                    "actual_selected_priority_actions": sum(p.get("reason") == "prioritize_feasible_local_link_test" for p in plans)},
                                "seed_reads": len(ledger.entries)-len(executed),
                                "competition_followup_probes": [competition_followup_probe(
                                    ledger, gap["proposed"], registry, runtime, rules, strategy) for gap in gaps],
                                "graded_competition_followup_probes": [competition_followup_probe(
                                    ledger, gap["proposed"], registry, runtime, rules, strategy, graded=True) for gap in gaps],
                                "graded_capture_audit_probes": [competition_followup_probe(
                                    ledger, gap["proposed"], registry, runtime, rules, strategy, graded=True, capture_audit=True) for gap in gaps],
                                "final_conditions": {c.identity: {k: v.value for k, v in c.conditions.items()}
                                                     for c, _ in final}})
    return records


def advisor_summary(records):
    counts, shapes = Counter(), Counter()
    for row in records:
        counts.update(row["decisions"])
        shapes.update(row["plan_shapes"])
    return {"scope": "oracle_seeded_base_advisor_native_read_probe_not_live_agent",
            "runs": len(records), "native_followups": sum(len(r["executed"]) for r in records),
            "validator_batch_plans": sum(r["validator_batch_plans"] for r in records),
            "planner_decisions": dict(counts), "plan_shapes": dict(shapes),
            "paired_trajectories": paired_summary(records), "records": records}


def probe(root, cohort, budgets=(1, 4)):
    from adapters import engine
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import observed_proposals, evaluate_snapshot_candidates
    cases, cohort_hash = load_cohort(cohort)
    records, seed_stats, advisor_records = [], [], []
    with engine(root) as runtime:
        from tools.cloudops import create_k8s_tools, build_tool_registry
        rules = runtime.component.load_rules()
        for case in cases:
            system, category, _ = case.split("/")
            if system != "boutique" or category not in {"admission", "scheduling"}:
                raise ValueError("Probe supports exposed Boutique admission and scheduling cases")
            path = root / "benchmark" / case
            cache = json.loads((path / "tool_cache.json").read_bytes())
            registry = build_tool_registry(create_k8s_tools(str(path), system=system, fault_category=category))
            kind = "deployment" if category == "admission" else "pod"
            seed, inspected, seen = [], 0, set()
            for tool, args, _ in parsed_queries(cache):
                if (tool != "DescribeResource" or RESOURCE_KINDS.get(args.get("resource_type")) != kind
                        or args.get("namespace") != "boutique" or not args.get("name")):
                    continue
                key = json.dumps(args, sort_keys=True)
                if key in seen:
                    continue
                seen.add(key)
                ledger = EvidenceLedger("boutique")
                append(ledger, registry, {"tool": tool, "arguments": args})
                inspected += 1
                if observed_proposals(ledger):
                    seed.append(ledger.steps[-1])
            def initial_ledger():
                ledger = EvidenceLedger("boutique")
                for step in seed:
                    ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1, action_type="tool", action_name=step.action_name,
                        action_input=step.action_input, observation=step.observation, error=step.error))
                return ledger
            candidates = [candidate.identity for candidate, _ in evaluate_snapshot_candidates(
                initial_ledger(), [], runtime.component, rules)]
            seed_stats.append({"case": case, "oracle_seed_reads_inspected": inspected,
                               "selected_seed_observations": len(seed), "candidate_count": len(candidates)})
            advisor_records.extend(advisor_probe(initial_ledger, registry, runtime, rules, case, budgets))
            for proposed in candidates:
                for budget in budgets:
                    for strategy in ("cdea", "direct_fill"):
                        ledger, attempted, plans, executed = initial_ledger(), set(), [], []
                        while True:
                            evaluated = evaluate_snapshot_candidates(ledger, [], runtime.component, rules)
                            plan, wire = snapshot_read_plan(evaluated, proposed, ledger, registry,
                                                          attempted, budget-len(executed), strategy)
                            plans.append(plan)
                            if wire is None:
                                break
                            if len(executed) >= budget:
                                break
                            attempted.add(plan["selected"])
                            append(ledger, registry, wire)
                            executed.append({"action": wire, "status": ledger.entries[-1]["status"]})
                            if len(executed) > budget:
                                raise ValueError("Planner exceeded declared follow-up budget")
                        final = next((c for c, _ in evaluated if c.identity == proposed), None)
                        records.append({"case": case, "candidate": proposed, "budget": budget, "strategy": strategy,
                                        "execution_limit": wire if len(executed) >= budget else None,
                                        "decisions": decision_counts(plans), "plan_shapes": dict(Counter(plan_shape(p) for p in plans)),
                                        "executed": executed,
                                        "final_conditions": {k: v.value for k, v in final.conditions.items()} if final else None,
                                        "max_distinct_batches": max(len(p["distinct_read_batches"]) for p in plans),
                                        "max_shared_read_actions": max(p["shared_read_actions"] for p in plans)})
    if not records:
        raise ValueError("No observation-derived candidate in development seed probe")
    counts, shapes = Counter(), Counter()
    for row in records:
        counts.update(row["decisions"])
        shapes.update(row["plan_shapes"])
    # The identical seed state is compared twice, once per policy. These
    # counts describe visited planner states, not independent samples.
    return {"scope": "oracle_seeded_native_read_probe_not_agent_performance",
            "cohort_sha256": cohort_hash, "cases": len(cases), "budgets": list(budgets),
            "planner_runs": len(records), "native_followups": sum(len(row["executed"]) for row in records),
            "planner_decisions": dict(counts), "plan_shapes": dict(shapes),
            "paired_trajectories": paired_summary(records),
            "runs_with_multiple_batches": sum(row["max_distinct_batches"] > 1 for row in records),
            "runs_with_shared_reads": sum(row["max_shared_read_actions"] > 0 for row in records),
            "seed_stats": seed_stats, "records": records, "advisor_probe": advisor_summary(advisor_records),
            "live_model_requests": 0}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    parser.add_argument("--cohort", type=Path, default=Path(__file__).with_name("development_cohort.json"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = probe(args.data_root, args.cohort)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2, sort_keys=True)
    summary = {k: v for k, v in report.items() if k != "records"}
    summary["advisor_probe"] = {k: v for k, v in report["advisor_probe"].items() if k != "records"}
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
