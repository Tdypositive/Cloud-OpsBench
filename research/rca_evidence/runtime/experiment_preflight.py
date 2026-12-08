"""Offline experiment readiness. No model requests, labels or unexecuted reads.

The strict snapshot X limitation is an explicit implementation boundary,
not something a provider connection or additional model tokens can repair.
"""
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from run_development import (ROOT, acquisition, acceptance, ranking, semantic_mode, case_path, revision, verify_plan)

# Audited validator families in the current strict snapshot dispatcher. None
# supplies a validated competitor-universe coverage certificate. Keep this
# capability statement in sync if a genuine coverage verifier is implemented.
SNAPSHOT_COVERAGE = {
    "creation": "no_attempt_bound_quota_and_account_inventory",
    "scheduling": "scheduler_plugin_universe_and_attempt_state_unverified",
    "service": "request_binding_and_listener_inventory_unverified",
    "startup": "registry_attempt_history_incomplete",
    "runtime": "probe_counterfactual_and_cgroup_attribution_unverified",
    "component": "local_node_and_pod_effect_only_complete_component_network_and_request_exclusion_unverified",
    "performance": "per_pod_series_and_request_path_binding_unverified",
    "uncovered": "no_snapshot_validator",
}


def budget_envelope(plan):
    runs = len(plan["assignments"]) * len(plan["arms"])
    settings = plan["settings"]
    return {"planned_cases": len(plan["assignments"]), "planned_runs": runs,
            "maximum_charged_tools": runs * settings["tools"],
            "maximum_model_requests": runs * settings["models"],
            "maximum_completion_tokens": runs * settings["models"] *
                    max(settings["diagnostic_tokens"], settings["review_tokens"]),
            "input_tokens_not_bounded_by_this_envelope": True}


def connection_status(plan, api_base):
    from adapters import model_configuration
    import os
    args = SimpleNamespace(model=plan["model"], api_base=api_base)
    endpoint_set = bool(api_base or os.environ.get("RCA_API_BASE") or os.environ.get("OPENAI_BASE_URL"))
    key_set = bool(os.environ.get("RCA_API_KEY") or os.environ.get("OPENAI_API_KEY") or
                   os.environ.get("DASHSCOPE_API_KEY"))
    try:
        model_configuration(args)
    except (ValueError, TypeError):
        valid = False
    else:
        valid = True
    return {"endpoint_configured": endpoint_set, "credential_configured": key_set,
            "configuration_validated": valid, "provider_connectivity_tested": False,
            "model_identity_verified": False}


def preflight(root, plan, api_base=None):
    from adapters import engine
    from asrs import snapshot_hooks
    from advisor_plan import validator_advice

    verify_plan(root, plan, revision(ROOT))
    registries, tools = Counter(), Counter()
    required = {"GetResources", "DescribeResource", "GetClusterConfiguration", "GetAppYAML"}
    with engine(root) as runtime:
        from tools.cloudops import build_tool_registry, create_k8s_tools
        rules = runtime.component.load_rules()
        r = runtime.kernel.r
        for arm in plan["arms"]:
            r.Settings(goal=r.SNAPSHOT_GOAL, acquisition=acquisition(arm), **plan["settings"])
            if not callable(snapshot_hooks(runtime, strict=acceptance(arm) == "strict",
                            bml_ablation=acceptance(arm) == "bml_ablation",
                            autonomous=acceptance(arm) == "autonomous", graded_bounded=acceptance(arm) == "graded_bounded",
                            observable=acceptance(arm) == "observable_sufficient",
                            semantic_assisted=semantic_mode(arm)=="assisted")):
                raise ValueError("Invalid stopping hook")
        for item in plan["assignments"]:
            case = item["case"]
            _, category, _ = case.split("/")
            path = case_path(root, case)
            if not (path / "metadata.json").is_file():
                raise ValueError("Native diagnostic input metadata unavailable: " + case)
            registry = build_tool_registry(create_k8s_tools(str(path), system="boutique", fault_category=category))
            if not required <= set(registry):
                raise ValueError("Missing shared native tool capability: " + case)
            registries[category] += 1
            tools.update(registry.keys())
        if plan.get("advisor_model") == "observed_validator_batches":
            with validator_advice(runtime.component, rules):
                pass
    return {"scope": "offline_development_readiness_not_live_or_confirmatory",
            "code_revision": plan["code_revision"], "cohort_sha256": plan.get("cohort_sha256"),
            **({"progress_recovery":plan["progress_recovery"]} if "progress_recovery" in plan else {}),
            "data_and_plan_verified": True, "native_registries_by_category": dict(registries),
            "native_tool_case_counts": dict(tools), "advisor_model": plan.get("advisor_model", "legacy_flat"),
            "arms": {a: {"acquisition": acquisition(a), "acceptance": acceptance(a), "ranking_mode": ranking(a), **({"semantic_mode":semantic_mode(a)} if semantic_mode(a)!="off" else {})} for a in plan["arms"]},
            "budget": budget_envelope(plan), "connection": connection_status(plan, api_base),
            "strict_snapshot_boundary": {"complete_competitor_coverage_validator_implemented": False,
                "families": SNAPSHOT_COVERAGE,
                "strict_positive_acceptance_validation_ready": False,
                "exploratory_abstention_control_only": True},
            "graded_boundary": {"local_certificate_domains": ["bound_service_backend_declared_route_predicates"],
                "provisional_native_submit": False, "global_x_unchanged": True},
            "live_model_requests": 0}
