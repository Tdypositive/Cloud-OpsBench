"""Freeze paired replays and same-ledger ASRS probes without reading labels.

python route_selectivity.py > frozen.jsonl
python score_route_selectivity.py frozen.jsonl

The control retains all route logic except the optional reuse of an
Endpoints inventory row. Candidate identities come from observed evidence.
Each is tested as the sole hypothetical draft, keeping the original rivals.
"""
from contextlib import nullcontext
import json
from unittest.mock import patch

from replay_link_context import ROOT, build_tool_registry, create_k8s_tools, replay
from asrs_bounded import graded_decide
from asrs_snapshot import evaluate_snapshot_candidates


def probe(ledger):
    before = [(e["step"], e["observation_sha256"]) for e in ledger.entries]
    results = {}
    for observed, _ in ledger.evaluated:
        if observed.scope != "snapshot":
            continue
        identity = observed.identity
        cause, target = identity.split("@", 1)
        draft = dict(root_cause=cause, fault_object=target)
        candidates = evaluate_snapshot_candidates(ledger, [draft], ledger.component, ledger.rules, observable=True)
        lead, _ = candidates[0]
        assert lead.identity == identity and lead.conditions == observed.conditions
        gate = graded_decide(candidates, proposed=identity, format_valid=True, observable=True)
        supported = "".join(k for k in "BMLX" if lead.conditions[k] == "supported")
        results[identity] = dict(supported=supported, decision=gate["decision"], reason=gate["reason"],
                                 material=bool(gate.get("material_rivals")),
                                 conflict=bool(gate.get("conflicting_candidates")),
                                 unique=gate["local_bml_candidates"] == [identity])
    assert before == [(e["step"], e["observation_sha256"]) for e in ledger.entries]
    return results


def run(path, family):
    case = path.parent.name
    rows = json.loads(path.read_bytes())["diagnostic_trace"]
    directory = ROOT / "benchmark/boutique" / family / case
    result = dict(case=family + "/" + case)
    for mode in ("prior", "reuse"):
        captured = {}
        def observe(ledger):
            captured["inventory"] = [d["named_route_endpoint_capture"]["inventory_refs"]
                                     for _,d in ledger.evaluated
                                     if d.get("named_route_endpoint_capture", {}).get("state") == "inventory_context"]
            captured["probes"] = probe(ledger)
        policy = (patch("asrs_workload.endpoint_inventory_context", return_value=None)
                  if mode == "prior" else nullcontext())
        with policy:
            registry = build_tool_registry(create_k8s_tools(str(directory), system="boutique", fault_category=family))
            trace = replay(rows, registry, "boutique", True, observe=observe)
        result[mode] = dict(**captured, reads=trace["reads"], verdicts=trace["verdicts"],
                            prefixes=len(trace["frames"]), visible=trace["frames"][-1]["visible_candidates"])
    return result


if __name__ == "__main__":
    for family in ("service", "runtime", "scheduling", "performance"):
        root = ROOT / "golden-trajectory/boutique" / family
        for path in sorted(root.glob("*/path1.json"), key=lambda p: int(p.parent.name)):
            print(json.dumps(run(path, family), sort_keys=True))
