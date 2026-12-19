"""Optional comparison of bound hypotheses. No ranking or causal verdict."""
from asrs_performance import performance_context
from cdea_candidate_sets import usable_refs


def resource_contrasts(ledger):
    context = performance_context(ledger, observable=True)
    ref = context["source_ref"]
    usable = usable_refs(ledger)
    if context["status"] != "observed_aggregate" or ref not in usable:
        return []
    # Use independent snapshot findings, never a draft or semantic overlay.
    bound = {}
    for candidate, info in ledger.evaluated:
        if (candidate.scope != "snapshot" or info.get("validator") != "snapshot_performance_context"
                or candidate.conditions["B"] != "supported"
                or any(candidate.conditions[k] != "unknown" for k in "MLX")
                or not candidate.binding.positive <= usable):
            continue
        bound[candidate.identity] = candidate.binding.positive - {ref}
    result = []
    for row in context["rows"]:
        target = row["target"]
        signal = row.get("cpu_signal")
        if not signal or sum(r["target"] == target for r in context["rows"]) != 1:
            continue
        cpu = "pod_cpu_overload@" + target
        network = "pod_network_delay@" + target
        shared = bound.get(cpu, set()) & bound.get(network, set())
        if not shared:
            continue
        result.append(dict(candidates=[cpu, network], binding_refs=sorted(shared),
                           alert_ref=ref, observed="service_cpu_rise_and_throttling",
                           latency_context="same_row_increase" if signal["latency_increases"] else "unverified",
                           limits="aggregate_only_no_pod_attribution_or_path_RTT_causes_may_coexist"))
    return result
