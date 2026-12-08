"""Expanded, label-blind Advisor probes on previously exposed development cases.

Inventory mode uses fixed namespace inventory reads without enumerating cache
keys. Oracle mode separately enumerates identity observations to test later
evidence states. Seed costs are reported separately from follow-up budgets.
Neither mode measures autonomous Agent performance.
"""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path

from benchmark_evidence_audit import ROOT, parsed_queries, RESOURCE_KINDS
from benchmark_plan_probe import append, advisor_probe, advisor_summary
from run_development import case_path, load_cohort, read


def exposed_cases(cohort):
    declared, digest = load_cohort(cohort)
    detailed = read(cohort)["provenance"]["detailed_reads_this_development_sequence"]
    if not isinstance(detailed, list) or not all(isinstance(c, str) for c in detailed):
        raise ValueError("Explicit development exposure list required")
    return sorted(set(declared) | set(detailed)), digest


def inventory_wires(namespace):
    return [{"tool": "GetResources", "arguments": {"namespace": namespace, "resource_type": kind}}
            for kind in ("pods", "deployments")]


def oracle_wires(cache, namespace):
    seen = set()
    for tool, args, _ in parsed_queries(cache):
        kind = RESOURCE_KINDS.get(args.get("resource_type"))
        if tool == "DescribeResource":
            if (kind not in {"pod", "deployment", "service"} or args.get("namespace") != namespace
                    or not args.get("name")):
                continue
        elif tool != "GetAlerts" or args:
            continue
        key = json.dumps([tool, args], sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        yield {"tool": tool, "arguments": args}


def seed_ledger(registry, wires):
    from evidence_ledger import EvidenceLedger
    ledger = EvidenceLedger("boutique")
    for wire in wires:
        if wire["tool"] in registry:
            append(ledger, registry, wire)
    return ledger


def final_condition_summary(records):
    counts = Counter()
    for row in records:
        conditions = row["final_conditions"]
        local = [v for v in conditions.values() if all(v[k] == "supported" for k in "BML")]
        counts["runs"] += 1
        counts["runs_with_candidates"] += bool(conditions)
        counts["runs_with_local_bml"] += bool(local)
        counts["runs_with_multiple_local_bml"] += len(local) > 1
        counts["runs_with_fully_supported_candidate"] += any(v["X"] == "supported" for v in local)
        counts["local_bml_x_unknown"] += sum(v["X"] == "unknown" for v in local)
        counts["local_bml_x_refuted"] += sum(v["X"] == "refuted" for v in local)
        counts["local_bml_x_conflict"] += sum(v["X"] == "conflict" for v in local)
    return dict(counts)


def competition_summary(records):
    counts, states, limits = Counter(), Counter(), Counter()
    for row in records:
        for gap in row.get("competition_gaps", []):
            counts["local_leads_with_unknown_x"] += 1
            counts["leads_with_admitted_rival_batch"] += bool(gap["eligible_rivals"])
            counts["leads_without_coverage_read"] += not gap["coverage_read_available"]
            counts["leads_with_bound_competitor_scope"] += bool(gap["scope_key"])
            states.update(rival["state"] for rival in gap["rivals"])
            limits.update(gap["coverage_limits"])
    return {"counts": dict(counts), "rival_states": dict(states),
            "coverage_limits": dict(limits), "scope": "terminal_read_availability_not_exclusion_proof"}


def local_bml_identities(row):
    return {key for key, condition in row["final_conditions"].items()
            if all(condition[k] == "supported" for k in "BML")}


def paired_bml_transitions(records):
    """Report local support gains/losses without interpreting them as accuracy."""
    pairs = {}
    for row in records:
        key = row["case"], row["candidate"], row["budget"]
        pairs.setdefault(key, {})[row["strategy"]] = row
    counts = Counter()
    changes = []
    for (case, candidate, budget), pair in sorted(pairs.items()):
        a, b = pair["cdea"], pair["direct_fill"]
        left, right = local_bml_identities(a), local_bml_identities(b)
        counts["pairs"] += 1
        counts["same_local_bml_set"] += left == right
        counts["cdea_only_local_bml"] += bool(left - right)
        counts["direct_fill_only_local_bml"] += bool(right - left)
        if a["final_conditions"] != b["final_conditions"]:
            changes.append({"case": case, "budget": budget,
                            "cdea_only_local_bml": sorted(left-right),
                            "direct_fill_only_local_bml": sorted(right-left)})
    return {"counts": dict(counts), "different_final_state_pairs": changes,
            "scope": "paired_local_evidence_support_not_accuracy"}


def competition_followup_summary(records, field="competition_followup_probes"):
    counts, statuses, witness_kinds, terminal, read_types = Counter(), Counter(), Counter(), Counter(), Counter()
    for row in records:
        for probe in row.get(field, []):
            if probe.get("terminal_status"):
                terminal[probe["terminal_status"]] += 1
            counts["probes"] += 1
            counts["probes_with_reads"] += bool(probe["reads"])
            counts["native_reads"] += len(probe["reads"])
            statuses.update(r["status"] for r in probe["reads"])
            read_types.update(str(r["action"]["tool"]) + ":" + str(r["action"]["arguments"].get("resource_type", "")) + ":" + r["status"] for r in probe["reads"])
            before, after = probe["initial_gap"] or {}, probe["final_gap"] or {}
            old = {r["cause"] for r in before.get("rivals", []) if r.get("capture_counterwitness")}
            new = {r["cause"] for r in after.get("rivals", []) if r.get("capture_counterwitness")}
            counts["probes_with_new_capture_counterwitness"] += bool(new-old)
            witness_kinds.update(r["capture_counterwitness"]["kind"] for r in after.get("rivals", [])
                                 if r.get("capture_counterwitness") and r["cause"] not in old)
            final = probe["final_conditions"].get(probe["proposed"], {})
            counts["probes_with_x_supported"] += final.get("X") == "supported"
    return {"counts": dict(counts), "read_statuses": dict(statuses), "new_witness_kinds": dict(witness_kinds),
            "terminal_statuses": dict(terminal), "read_types":dict(read_types),
            "scope": "separate_extra_two_read_budget_not_advisor_cost_or_accuracy"}


def first_bml_cost(row):
    # None is right-censored, not a zero-cost success. The seed cost is
    # separated because oracle initialization has privileged information.
    points = row["condition_checkpoints"]
    if not points or [p["calls"] for p in points] != list(range(len(row["executed"])+1)):
        raise ValueError("Incomplete evidence checkpoint sequence")
    return next((p["calls"] for p in points if p["local_bml"]), None)


def paired_first_bml(records):
    pairs = {}
    for row in records:
        key = row["case"], row["candidate"], row["budget"]
        pair = pairs.setdefault(key, {})
        if row["strategy"] in pair:
            raise ValueError("Duplicate BML cost arm")
        pair[row["strategy"]] = row
    counts, costs, hit_curve = Counter(), {"cdea": Counter(), "direct_fill": Counter()}, {}
    for (case, candidate, budget), pair in sorted(pairs.items()):
        if set(pair) != {"cdea", "direct_fill"}:
            raise ValueError("Incomplete BML cost pair")
        a, b = pair["cdea"], pair["direct_fill"]
        left, right = first_bml_cost(a), first_bml_cost(b)
        counts["pairs"] += 1
        counts["both_reached"] += left is not None and right is not None
        counts["neither_reached"] += left is None and right is None
        counts["cdea_only_reached"] += left is not None and right is None
        counts["direct_fill_only_reached"] += right is not None and left is None
        if left is not None and right is not None:
            counts["cdea_first_fewer_calls"] += left < right
            counts["direct_fill_first_fewer_calls"] += right < left
            counts["same_first_calls"] += left == right
        for strategy, first in (("cdea", left), ("direct_fill", right)):
            costs[strategy][str(first) if first is not None else "not_reached"] += 1
            curve = hit_curve.setdefault(str(budget), {}).setdefault(strategy, [0]*(budget+1))
            if first is not None:
                for t in range(first, budget+1):
                    curve[t] += 1
    return {"counts": dict(counts), "first_read_cost_histograms": {k: dict(v) for k,v in costs.items()},
            "ever_reached_by_followup_budget": hit_curve,
            "scope": "first_observed_local_bml_not_accuracy_or_stable_acceptance"}


def summarize(records):
    summary = advisor_summary(records)
    summary.pop("records")
    summary["final_condition_summary"] = final_condition_summary(records)
    summary["competition_summary"] = competition_summary(records)
    summary["competition_followup_summary"] = competition_followup_summary(records)
    summary["graded_competition_followup_summary"] = competition_followup_summary(records, "graded_competition_followup_probes")
    summary["graded_capture_audit_summary"] = competition_followup_summary(records, "graded_capture_audit_probes")
    summary["paired_bml_transitions"] = paired_bml_transitions(records)
    summary["paired_first_bml"] = paired_first_bml(records)
    priority = {"cdea": Counter(), "direct_fill": Counter()}
    for row in records:
        priority[row["strategy"]].update(row.get("local_link_priority", {}))
    summary["local_link_priority"] = {k: dict(v) for k, v in priority.items()}
    return summary


def probe(root, cohort, budgets=(4, 8)):
    from adapters import engine
    from asrs_snapshot import observed_proposals
    cases, digest = exposed_cases(cohort)
    modes = {"fixed_inventory": [], "oracle_identity": []}
    seeds = []
    with engine(root) as runtime:
        from tools.cloudops import create_k8s_tools, build_tool_registry
        rules = runtime.component.load_rules()
        for case in cases:
            system, category, _ = case.split("/")
            path = case_path(root, case)
            registry = build_tool_registry(create_k8s_tools(str(path), system=system, fault_category=category))
            # No cache-key enumeration is used to initialize inventory mode.
            wires = inventory_wires("boutique")
            for mode in modes:
                if mode == "oracle_identity":
                    cache = json.loads((path / "tool_cache.json").read_bytes())
                    wires = list(oracle_wires(cache, "boutique"))
                def initial_ledger():
                    return seed_ledger(registry, wires)
                ledger = initial_ledger()
                seeds.append({"mode": mode, "case": case, "seed_reads": len(ledger.entries),
                              "seed_observed": sum(e["status"] == "observed" for e in ledger.entries),
                              "seed_proposals": len(observed_proposals(ledger))})
                modes[mode].extend(advisor_probe(initial_ledger, registry, runtime, rules, case, budgets))
    summaries = {}
    for mode, records in modes.items():
        summary = summarize(records)
        summary["scope"] = mode + "_controlled_base_advisor_native_reads_not_live_agent"
        summary["by_category"] = {category: summarize([r for r in records if r["case"].split("/")[1] == category])
                                  for category in sorted({c.split("/")[1] for c in cases})}
        summaries[mode] = summary
    return {"scope": "exposed_development_native_read_probe_not_accuracy",
            "cohort_sha256": digest, "cases": len(cases), "budgets": list(budgets),
            "summaries": summaries, "seeds": seeds, "records": modes, "live_model_requests": 0}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    parser.add_argument("--cohort", type=Path, default=Path(__file__).with_name("development_cohort.json"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = probe(args.data_root, args.cohort)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, sort_keys=True)
    print(json.dumps({k: v for k, v in result.items() if k not in {"records", "seeds", "summaries"}}
                     | {"summaries": {m: {k: v for k, v in s.items() if k != "by_category"}
                                     for m, s in result["summaries"].items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
