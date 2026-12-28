"""Source inventory and executed function coverage, not a count of if-statements."""
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
import sys

from adapters import REPO, engine
from cdea_quiet_placement import PlacementLedger
import cdea_integrated
from object_trajectory import read

# Primary responsibility only. Mixed modules still contain domain assumptions.
GROUPS = {
    "common": "cdea actions binding_followup candidate_projection context_matrix prompt_context quality",
    "mixed": ("advisor candidate_sets comparison_inputs contrast dependency_plan diagnostic_goals "
              "focused_progress gap_guidance integrated mechanism_context observation_goals "
              "online_state question_frontier scope_comparison stagnation"),
    "offline_or_paired": ("certificate_pairs component_pairs native_pairs offer_pairs "
                          "ranking_ablation workload_pairs"),
    "domain": ("address_comparison backend_routes bound_source_identity component_discovery conditional "
               "creation_contrast endpoint_discovery entry_logs event_delivery filters latency_contrast "
               "log_roles manifest_route node_probe observed_coverage placement_contrast placement_controls "
               "pod_views quiet_placement resource_contrast route_comparison route_continuation "
               "route_inventory scoped_checks selector_context selector_continuation service_parameters "
               "source_effect_contrast static_contrast topology workload_checks workload_discovery"),
}


def cdea_sources(base):
    """Keep paired scripts in the historical inventory, outside runtime imports."""
    sources = {}
    for root in (base / "runtime", base / "audits/pairs"):
        for path in root.rglob("cdea*.py"):
            if path.stem in sources:
                raise ValueError(f"Duplicate CDEA module: {path.stem}")
            sources[path.stem] = path
    return sources


def inventory(records):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    files = cdea_sources(REPO / "research/rca_evidence")
    groups = {("cdea_"+s if s != "cdea" else s): cat for cat, words in GROUPS.items() for s in words.split()}
    assert set(groups) == set(files) and len(groups) == sum(len(v.split()) for v in GROUPS.values())
    covered = Counter()
    calls = set()

    def mark(frame, event, arg):
        if event == "call" and frame.f_code.co_name != "<module>":
            key = frame.f_globals.get("__name__")
            if key in files:
                calls.add(key)

    tools = 0
    offers, decisions = {}, Counter()
    with engine(REPO) as rt:
        rules = rt.component.load_rules()
        for idx, (file, case, n, *_) in enumerate(records):
            trace = read(file)
            reg = build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]), fault_category=case[0]))
            calls.clear()
            prev = sys.getprofile()
            try:
                sys.setprofile(mark)
                ledger = PlacementLedger(trace["metadata"]["namespace"], rt.component, rules)
                obj = SimpleNamespace(ledger=ledger, registry=reg, records=[])
                history = []
                for s in trace["steps"][:n-1]:
                    step = SimpleNamespace(**dict({"prompt":""}, **s))
                    history.append(step)
                    if step.action_type == "tool":
                        tools += 1
                        ledger.append(step)
                        cdea_integrated.advance(obj, history, address=True)
                        record = obj.records[-1]
                        decisions[record["reason"]] += 1
                        if record["reason"] == "offer":
                            offers[idx, step.step_id] = record["packet"]["check"]
            finally:
                sys.setprofile(prev)
            covered.update(calls)
    return offers, dict(prefix_tools=tools, decisions=decisions, groups=dict(Counter(groups.values())),
                called_files=len(covered), files={k:dict(group=groups[k], traces=covered[k])
                                                 for k in files})
