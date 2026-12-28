"""Audit observation-goal disposition without interpreting evidence as truth.

Count one app/dimension at a fixed prefix. Distinguish actual displayed
values from an attempted call. No extra tool, case labels, hidden cache
lookup or model inference. A displayed value is not a complete mechanism.
"""
from collections import Counter


def goal_disposition(ledger,registry,remaining,ordinary_plan,fresh):
    from cdea_observation_goals import resource_comparison_goals
    from cdea_comparison_inputs import resource_configuration
    from cdea_dependency_plan import dependency_plan
    from cdea_actions import validated_arguments
    from asrs_code_defect import app_binding
    from observation_helpers import action_key
    from performance_code_scope import ledger_source_scope
    from performance_semantic_review import MAX_FILES

    counts=Counter()
    goals=resource_comparison_goals(ledger)
    for app,dimensions in goals.items():
        args=validated_arguments("GetAppYAML",{"app_name":app},registry,ledger.namespace)
        matching=[e for e in ledger.entries if e["tool"]=="GetAppYAML" and
                  e["args"].get("app_name")==app]
        observed=[e for e in matching if e["status"]=="observed" and not e.get("error")]
        binding,_=app_binding(ledger,app)
        raw={ledger.raw(e["step"]) for e in observed}
        values=resource_configuration(next(iter(raw)),ledger.namespace,app) if len(raw)==1 else []
        plan=None
        for dimension in dimensions:
            counts["resource_dimensions_observed"]+=1
            unit="cores" if dimension=="cpu" else "bytes"
            fields={f"{group}_{dimension}_{unit}" for group in ("requests","limits")}
            if len(raw)>1 or binding.verdict in {"refuted","conflict"}:
                status="conflicting_or_refuted_scope"
            elif any(fields & v.keys() for v in values):
                status="displayed_dimension_value"
            elif matching:
                status="attempted_without_displayed_dimension_value"
            elif args is None:
                status="unregistered_or_invalid_scope"
            elif remaining<=0:
                status="budget_exhausted"
            else:
                if plan is None:
                    plan=dependency_plan(ledger,registry,remaining,proactive=True)
                if (plan["wire"] is not None and plan["wire"]["tool"]=="GetAppYAML"
                        and action_key(plan["wire"]["tool"],plan["wire"]["arguments"])==action_key("GetAppYAML",args)):
                    status=("ordinary_plan_precedence" if ordinary_plan else
                            "not_fresh_native_boundary" if not fresh else "eligible_proactive_goal")
                else:
                    status="not_selected_by_current_dependency_policy"
            counts["resource_disposition:"+status]+=1
    # Scope from actual listing/reading attempts only. No source contents
    # are evaluated as deployed execution or causal proof.
    apps={e["args"].get("app_name") for e in ledger.entries if e["tool"] in {"ListCodeFiles","GetSourceCode"}
          and isinstance(e["args"].get("app_name"),str) and e["args"]["app_name"]}
    for app in apps:
        scope=ledger_source_scope(ledger,app)
        counts["source_scope_app_prefixes"]+=1
        counts["source_scope:"+scope["status"]]+=1
        if scope["status"] in {"partial_listed_sources_observed","listed_no_verified_source"}:
            missing=scope["listed_count"]-scope["observed_count"]
            counts["source_missing_displayed_paths"]+=missing
            if scope["listed_count"]>MAX_FILES:
                counts["source_incomplete:scope_limit"]+=1
            elif scope["attempted_count"]>scope["observed_count"]:
                counts["source_incomplete:attempted_unverified"]+=1
            elif missing>remaining:
                counts["source_incomplete:budget"]+=1
            else:
                counts["source_incomplete:potential_fresh_paths"]+=1
    return dict(counts)
