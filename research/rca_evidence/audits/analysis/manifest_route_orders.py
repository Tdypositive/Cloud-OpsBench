"""Offline order sensitivity on the same three reference observations.

Select only trajectories with exactly one native input of each kind.
Drop all other observations in both arms to isolate the ordering effect.
Never treat a permutation as an independent accuracy observation.
"""
from collections import defaultdict
from itertools import permutations
import json
from unittest.mock import patch

from replay_link_context import ROOT, build_tool_registry, create_k8s_tools, native_step, replay
from cdea_manifest_route import discovery
from observation_helpers import resource_type


def kind(step):
    args = step.action_input
    if step.action_name == "GetAppYAML":
        return "Y"
    if step.action_name == "GetResources" and not args.get("name") and not args.get("label_selector"):
        resource = resource_type(args)
        if resource in {"service", "services", "svc"}:
            return "S"
        if resource == "pods":
            return "P"
    return None


def last_manifest_only(ledger, registry):
    if ledger.entries and ledger.entries[-1]["tool"] == "GetAppYAML":
        return discovery(ledger, registry)
    return None


def measure(rows, directory, policy):
    reg = build_tool_registry(create_k8s_tools(str(directory), system="boutique", fault_category="service"))
    with patch("cdea_manifest_route.discovery", policy):
        result = replay(rows, reg, "boutique", True)
    assert all(not f["displayed_refs"] for f in result["frames"][:-1])
    return {key:result[key] for key in ("reads", "gate_probes", "verdicts")} | {
        "visible": result["frames"][-1]["displayed_refs"]}


def main():
    root = ROOT / "golden-trajectory/boutique/service"
    cases = before = after = 0
    for path in root.glob("*/path1.json"):
        inputs = defaultdict(list)
        for n, row in enumerate(json.loads(path.read_bytes())["diagnostic_trace"], 1):
            inputs[kind(native_step(n, row))].append(row)
        if not all(len(inputs[key]) == 1 for key in "YSP"):
            continue
        cases += 1
        directory = ROOT / "benchmark/boutique/service" / path.parent.name
        results = []
        for order in permutations("YSP"):
            rows = [inputs[k][0] for k in order]
            prior = measure(rows, directory, last_manifest_only)
            current = measure(rows, directory, discovery)
            before += bool(prior["reads"])
            after += bool(current["reads"])
            if prior["reads"]:
                assert prior == current
            results.append(current)
        assert all(out == results[0] for out in results)
    assert cases
    print(json.dumps(dict(cases=cases, permutations=cases*6, prior_reads_triggered=before,
                          current_reads_triggered=after, provider_calls=0)))


if __name__ == "__main__":
    main()
