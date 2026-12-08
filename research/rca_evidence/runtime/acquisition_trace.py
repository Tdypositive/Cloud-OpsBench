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
        quality = plan.get("quality_priority")
        if isinstance(quality,dict):
            if quality.get("status")=="evaluated":
                counts["quality_evaluated"]+=1
                if quality.get("changed_selection") is True:
                    counts["quality_changed_legacy_selection"]+=1
            elif quality.get("status")=="search_limited":
                counts["quality_search_limited"]+=1
        joint=plan.get("joint_priority")
        if isinstance(joint,dict):
            if joint.get("status")=="evaluated":
                counts["joint_evaluated"]+=1
                if joint.get("changed_selection") is True:
                    counts["joint_changed_quality_selection"]+=1
            elif joint.get("status")=="search_limited":
                counts["joint_search_limited"]+=1
        if comparison["search_limited"]:
            counts["search_limited"] += 1
        if status == "different" and comparison["cdea_nominal_calls"] < comparison["direct_fill_nominal_calls"]:
            counts["different_cdea_shorter_nominal"] += 1
        if status == "different" and comparison["cdea_nominal_calls"] > comparison["direct_fill_nominal_calls"]:
            counts["different_direct_fill_shorter_nominal"] += 1
    return dict(counts)


def wire_identity(tool, arguments):
    """Known equivalent argument spellings only, not inferred intent."""
    from observation_helpers import resource_type
    if not isinstance(arguments, dict):
        return None
    args = dict(arguments)
    if "resource_type" in args:
        args["resource_type"] = resource_type(args)
    if tool == "DescribeResource" and args.get("resource_type") in {"node", "nodes"}:
        args["resource_type"] = "nodes"
        args.pop("namespace", None)
    return tool, args


def advice_adoption(advice, trace):
    counts = Counter()
    by_step = {}
    for step in (trace or {}).get("steps", []):
        by_step.setdefault(step.get("step_id"), []).append(step)
    rows = [row for row in advice or [] if isinstance(row.get("recommended"), dict)]
    per_round = Counter(row.get("round") for row in rows)
    for row in rows:
        counts["recommendations"] += 1
        round_id = row.get("round")
        if type(round_id) is not int or per_round[round_id] != 1 or len(by_step.get(round_id, [])) != 1:
            counts["unmatched_or_ambiguous_round"] += 1
            continue
        step, = by_step[round_id]
        if step.get("action_type") != "tool":
            counts["non_tool_next_action"] += 1
            continue
        recommended = row["recommended"]
        tool, args = recommended.get("tool"), recommended.get("arguments")
        actual_tool, actual_args = step.get("action_name"), step.get("action_input")
        if tool == actual_tool and args == actual_args:
            counts["exact_next_action_match"] += 1
        elif wire_identity(tool,args) == wire_identity(actual_tool,actual_args) and isinstance(args,dict):
            counts["known_alias_next_action_match"] += 1
        else:
            counts["different_next_tool_action"] += 1
    return dict(counts)


def collect(advice, reviews, trace=None):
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
    automatic = [read for event in reviews for read in event.get("strict_followups", [])]
    return {"advisor": decision_counts(advisor), "snapshot_planner": decision_counts(followups),
            "legacy_last_plan_only_events": partial, "missing_advice_file": advice is None,
            "advice_adoption": advice_adoption(advice, trace),
            "strict_automatic_read_statuses": dict(Counter(row.get("status","unknown") for row in automatic))}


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
    for key in ("advice_adoption", "strict_automatic_read_statuses"):
        totals = Counter()
        for record in records:
            totals.update(record.get("acquisition_trace", {}).get(key, {}))
        result[key] = dict(totals)
    result["advice_adoption_scope"] = "same_round_recorded_wire_match_not_causal_model_influence"
    result["scope"] = "same_nominal_action_pool_not_trajectory_effect"
    return result
