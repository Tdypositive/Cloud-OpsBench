"""Descriptive same-pool policy comparisons, not counterfactual Agent effects."""
from collections import Counter


def decision_counts(plans):
    counts = Counter()
    for plan in plans:
        if not isinstance(plan, dict) or not plan:
            continue
        counts["plans"] += 1
        comparison = plan.get("policy_comparison")
        if not comparison:
            counts["unrecorded_comparison"] += 1
            continue
        status = comparison["status"]
        if status not in {"same", "different", "no_feasible_action"}:
            raise ValueError("Unknown acquisition comparison status")
        if plan["selected"] != comparison[plan["strategy"]]:
            raise ValueError("Selected action disagrees with the logged strategy")
        if (status == "no_feasible_action") != (comparison["cdea"] is None and comparison["direct_fill"] is None):
            raise ValueError("Invalid no-action comparison")
        if status != "no_feasible_action" and (
                comparison["cdea"] is None or comparison["direct_fill"] is None
                or (comparison["cdea"] == comparison["direct_fill"]) != (status == "same")):
            raise ValueError("Invalid action comparison")
        counts[status] += 1
        if comparison["search_limited"]:
            counts["search_limited"] += 1
        if status == "different" and comparison["cdea_nominal_calls"] < comparison["direct_fill_nominal_calls"]:
            counts["different_cdea_shorter_nominal"] += 1
        if status == "different" and comparison["cdea_nominal_calls"] > comparison["direct_fill_nominal_calls"]:
            counts["different_direct_fill_shorter_nominal"] += 1
    return dict(counts)


def collect(advice, reviews):
    """New runs preserve all plans; historical single-plan logs are partial."""
    advisor = [row.get("decision") for row in (advice or [])]
    followups = []
    partial = 0
    for event in reviews:
        if "runtime_plans" in event:
            followups.extend(event["runtime_plans"])
        elif event.get("runtime_plan"):
            followups.append(event["runtime_plan"])
            partial += 1
    return {"advisor": decision_counts(advisor), "snapshot_planner": decision_counts(followups),
            "legacy_last_plan_only_events": partial, "missing_advice_file": advice is None}


def aggregate(records):
    result = {}
    for stage in ("advisor", "snapshot_planner"):
        counts = Counter()
        for record in records:
            counts.update(record.get("acquisition_trace", {}).get(stage, {}))
        feasible = counts["same"] + counts["different"]
        result[stage] = {"counts": dict(counts), "feasible_compared_plans": feasible,
                         "different_fraction": counts["different"] / feasible if feasible else None,
                         "runs_with_difference": sum(
                             bool(row.get("acquisition_trace", {}).get(stage, {}).get("different")) for row in records)}
    result["runs_without_trace"] = sum("acquisition_trace" not in record for record in records)
    result["runs_without_advice_file"] = sum(
        bool(row.get("acquisition_trace", {}).get("missing_advice_file")) for row in records)
    result["legacy_last_plan_only_events"] = sum(
        row.get("acquisition_trace", {}).get("legacy_last_plan_only_events", 0) for row in records)
    result["scope"] = "same_nominal_action_pool_not_trajectory_effect"
    return result
