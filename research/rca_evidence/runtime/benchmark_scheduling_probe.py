"""Label-blind native-read probe of supported Boutique snapshot categories.

The recorded query-key enumeration is an oracle source-availability analysis,
not the autonomous Agent's trajectory, accuracy, or efficiency.
"""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

from benchmark_evidence_audit import ROOT, case_paths, parsed_queries, RESOURCE_KINDS
from asrs_scheduling import CAUSES
from asrs_workload import SERVICE_CAUSES, STARTUP_CAUSES
from asrs_runtime_faults import CAUSES as RUNTIME_CAUSES
from asrs_performance import performance_proposals
from asrs_decision import decide


CAUSES_BY_CATEGORY = {"scheduling": CAUSES, "service": SERVICE_CAUSES, "startup": STARTUP_CAUSES, "infrastructure": frozenset(), "runtime": RUNTIME_CAUSES, "performance": frozenset()}


def probe(root, category="scheduling"):
    if category not in CAUSES_BY_CATEGORY:
        raise ValueError("Unsupported category")
    causes = CAUSES_BY_CATEGORY[category]
    from adapters import engine
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot
    rows = []
    with engine(root) as runtime:
        from tools.snapshot import KubernetesTools
        rules = runtime.component.load_rules()
        for cache, case in case_paths(root, "boutique"):
            if case.split("/")[1] != category:
                continue
            recorded = json.loads(cache.read_bytes())
            native = KubernetesTools(str(cache.parent), system="boutique", namespace="boutique")
            ledger = EvidenceLedger("boutique")
            seen = set()
            for tool, args, _ in parsed_queries(recorded):
                kind = RESOURCE_KINDS.get(args.get("resource_type"))
                if tool == "DescribeResource":
                    if kind not in {"pod", "replicaset", "deployment", "node", "service"} or not args.get("name"):
                        continue
                    if kind != "node" and args.get("namespace") != "boutique":
                        continue
                    args = dict(args)
                    args.setdefault("namespace", None)
                elif tool == "CheckServiceConnectivity" and category == "runtime":
                    if args.get("namespace") != "boutique" or not args.get("service_name") or type(args.get("port")) is not int:
                        continue
                elif tool == "GetAlerts" and category == "performance":
                    if args:
                        continue
                elif tool == "CheckNodeServiceStatus" and category == "infrastructure":
                    if not args.get("node_name") or not args.get("service_name"):
                        continue
                elif tool not in {"GetClusterConfiguration", "GetAppYAML"}:
                    continue
                signature = (tool, json.dumps(args, sort_keys=True))
                if signature in seen:
                    continue
                seen.add(signature)
                try:
                    raw = getattr(native, tool)(**args)
                    error = None
                except (TypeError, ValueError) as exc:
                    raw, error = "", type(exc).__name__
                if not isinstance(raw, str):
                    raw = json.dumps(raw, ensure_ascii=False)
                ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1, action_name=tool,
                              action_input=args, observation=raw, error=error))
            if category == "scheduling":
                apps = {pod["labels"]["app"] for _, pod in ledger.facts("pod")
                        if pod["status"] == "Pending" and pod["scheduler_events"] and (pod.get("labels") or {}).get("app")}
            elif category == "startup":
                apps = {pod["labels"]["app"] for _, pod in ledger.facts("pod")
                        if pod["status"] == "Pending" and (pod.get("labels") or {}).get("app")}
            elif category == "runtime":
                apps = {pod["labels"]["app"] for _, pod in ledger.facts("pod")
                        if pod["status"] in {"Pending", "Running"} and (pod.get("labels") or {}).get("app")}
            elif category in {"infrastructure", "performance"}:
                apps = set()
            else:
                apps = {pod["labels"]["app"] for _, pod in ledger.facts("pod")
                        if pod["status"] == "Running" and (pod.get("labels") or {}).get("app")}
            candidates, details, evaluated = [], [], []
            proposals = [{"root_cause": cause, "fault_object": "app/" + app}
                         for app in sorted(apps) for cause in sorted(causes)]
            if category == "infrastructure":
                # Generate component candidates from admitted tool identities.
                # Component rules may independently judge active and stopped.
                identities = {(cause, e["args"]["node_name"])
                              for cause, rule in rules.items() for e in ledger.entries
                              if e["tool"] == "CheckNodeServiceStatus" and e["status"] == "observed"
                              and e["args"].get("service_name") == rule.component
                              and e["args"].get("node_name")}
                from asrs_component_effect import COMPONENT_CAUSES, state
                from asrs_scheduling import observed_rows
                for entry, raw in observed_rows(ledger):
                    args = entry["args"]
                    node, service = args.get("node_name"), args.get("service_name")
                    if (entry["tool"] == "CheckNodeServiceStatus" and node
                            and service in COMPONENT_CAUSES.values()
                            and state(raw,node,service) == "stopped"):
                        identities.update((cause,node) for cause in COMPONENT_CAUSES)
                proposals = [{"root_cause": cause, "fault_object": "node/" + node}
                             for cause, node in sorted(identities)]
            if category == "performance":
                proposals = performance_proposals(ledger)
            for proposal in proposals:
                candidate, info = evaluate_snapshot(ledger, proposal, runtime.component, rules)
                candidates.append(candidate)
                evaluated.append((candidate, info))
                details.append({"identity": candidate.identity,
                                "conditions": {k: v.value for k, v in candidate.conditions.items()},
                                "blocked_nodes": info.get("blocked_nodes", {}),
                                "link_limit": info.get("link_limit"), "reason": info.get("reason"),
                                "unclassified_restrictions": info.get("unclassified_restrictions", []),
                                "local_mechanisms": info.get("local_mechanisms", []),
                                "placement_sets": info.get("placement_sets", {}),
                                "anti_affinity_witness_refs": info.get("anti_affinity_witness_refs", {}),
                                "secret_context": info.get("secret_context", {}),
                                "probe_context": info.get("probe_context", {}),
                                "port_effect_corroboration": info.get("port_effect_corroboration", {}),
                                "memory_context": info.get("memory_context", {}),
                                "performance_context": info.get("performance_context", {}),
                                "component_effect": info.get("component_effect", {}),
                                "coverage_limits": info.get("coverage_limits", [])})
            local = [candidate.identity for candidate in candidates
                     if decide(candidates, scope="snapshot", proposed=candidate.identity, format_valid=True,
                               remaining_tools=0, remaining_models=0,
                               acceptance_policy="bml_ablation")["decision"] == "accept"]
            from asrs_bounded import graded_decide
            graded = [graded_decide(evaluated, proposed=c.identity, format_valid=True,
                                    remaining_tools=0, remaining_models=0)
                      for c in candidates if all(c.conditions[k] == "supported" for k in "BML")]
            rows.append({"case": case, "native_reads": len(ledger.entries), "pending_apps": sorted(apps),
                         "candidates": details, "local_ablation_opportunities": local,
                         "graded_local_opportunities": graded})
    if not rows:
        raise ValueError("No Boutique " + category + " caches found")
    candidates = [c for row in rows for c in row["candidates"]]
    local = [identity for row in rows for identity in row["local_ablation_opportunities"]]
    by_cause = dict(Counter(identity.split("@", 1)[0] for identity in local))
    bml = [c for c in candidates if all(c["conditions"][k] == "supported" for k in "BML")]
    return {"scope": "oracle_native_read_opportunity_not_agent_performance",
            "mechanism_supported_by_cause": dict(Counter(c["identity"].split("@", 1)[0] for c in candidates if c["conditions"]["M"] == "supported")),
            "cases_with_joint_observed_cover": sum(any(c["placement_sets"].get("joint_cover_only") for c in row["candidates"]) for row in rows),
            "cases_with_anti_affinity_witnesses": sum(any(c["anti_affinity_witness_refs"] for c in row["candidates"]) for row in rows),
            "cases_with_matched_secret_warning": sum(any(c["secret_context"].get("template_warning_match") for c in row["candidates"]) for row in rows),
            "cases_with_component_effect_corroboration": sum(any(c["component_effect"] for c in row["candidates"]) for row in rows),
            "cases_with_independent_port_effect_corroboration": sum(any(c["port_effect_corroboration"] for c in row["candidates"]) for row in rows),
            "category": category, "cases": len(rows), "cases_with_candidate_apps": sum(bool(row["pending_apps"]) for row in rows),
            "cases_with_pending_apps": sum(bool(row["pending_apps"]) for row in rows) if category in {"scheduling", "startup"} else None,
            "cases_with_candidates": sum(bool(row["candidates"]) for row in rows),
            "candidate_count": len(candidates), "bml_supported": len(bml),
            "bml_supported_by_x": dict(Counter(c["conditions"]["X"] for c in bml)),
            "fully_qualified": sum(all(v == "supported" for v in c["conditions"].values()) for c in candidates),
            "cases_with_unique_local_ablation_opportunity": len(local),
            "graded_candidate_terminal_statuses": dict(Counter(g["terminal_status"] for row in rows
                                                       for g in row["graded_local_opportunities"])),
            "graded_bounded_accepted_cases": sum(any(g["terminal_status"] == "resolved_bounded_local" for g in
                                                    row["graded_local_opportunities"]) for row in rows),
            "graded_provisional_cases": sum(any(g["terminal_status"] == "provisionally_resolved" for g in
                                                row["graded_local_opportunities"]) for row in rows),
            "local_opportunities_by_cause": by_cause, "case_rows": rows, "live_model_requests": 0}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    parser.add_argument("--category", choices=tuple(CAUSES_BY_CATEGORY), default="scheduling")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = probe(args.data_root, args.category)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps({k: v for k, v in result.items() if k != "case_rows"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
