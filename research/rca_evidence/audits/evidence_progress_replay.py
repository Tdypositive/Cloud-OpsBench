"""Offline development replay. No model dispatch. Labels only enter after projection."""
from collections import defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "research/rca_evidence/runtime"))
sys.path.insert(0, str(ROOT / "agents/cloudops_skill_agent/tools"))
from snapshot import KubernetesTools
from evidence_ledger import EvidenceLedger
from asrs_performance import performance_proposals
from cdea_diagnostic_goals import placement_offers, diagnostic_questions


def node_bindings(ledger, candidates):
    from asrs_snapshot import evaluate_snapshot
    from asrs_node_scope import assess_nodes
    from asrs_performance import NODE_CAUSES
    rows = [evaluate_snapshot(ledger, dict(root_cause=cause, fault_object=target),
                              None, {}, observable=True)
            for target, cause in sorted(candidates) if cause in NODE_CAUSES]
    old = {c.identity.split("@")[1] for c,_ in rows if c.conditions["B"] == "supported"}
    new = assess_nodes(ledger, rows, None)
    for (before,_), (after,_) in zip(rows, new, strict=True):
        assert before.identity == after.identity
        assert all(before.conditions[k] == after.conditions[k] for k in "MLX")
    return old, {c.identity.split("@")[1] for c,_ in new if c.conditions["B"] == "supported"}


def replay_node_descriptions(path, ledger, candidates):
    """Exercise the new scoped B offers against the actual registered tools.

    Treat each observed node as a hypothetical lead, never select by label.
    This is a capability audit, not a policy that sweeps nodes in live runs.
    """
    from asrs_snapshot import evaluate_snapshot
    from asrs_node_scope import assess_nodes
    from asrs_performance import NODE_CAUSES
    from cdea_actions import select_check, validated_arguments
    native_path = str(ROOT / "agents/cloudops_skill_agent")
    if native_path not in sys.path:
        sys.path.insert(0, native_path)
    from tools.cloudops import build_tool_registry, create_k8s_tools
    registry = build_tool_registry(create_k8s_tools(
        str(path), system=path.parents[1].name, fault_category=path.parent.name))
    def evaluate():
        return [evaluate_snapshot(ledger, dict(root_cause=cause, fault_object=target),
                    None, {}, observable=True)
                for target, cause in sorted(candidates) if cause in NODE_CAUSES]
    baseline = assess_nodes(ledger, evaluate(), None)
    offered, admitted, dispatched = set(), set(), set()
    for candidate, _ in baseline:
        rows = assess_nodes(ledger, evaluate(), candidate.identity)
        lead, info = next(row for row in rows if row[0].identity == candidate.identity)
        for offer in info.get("next_checks", []):
            if offer["tool"] != "DescribeResource":
                continue
            name = offer["arguments"]["name"]
            offered.add(name)
            _, accepted = select_check([offer], ledger, registry)
            if not accepted:
                continue
            args = validated_arguments(offer["tool"], offer["arguments"], registry, ledger.namespace)
            assert args is not None
            admitted.add(name)
            with redirect_stdout(StringIO()):
                raw = registry["DescribeResource"]._run(**args)
            ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1,
                action_name="DescribeResource", action_input=args,
                observation=str(raw), error=None))
            assert name not in dispatched
            dispatched.add(name)
    final = assess_nodes(ledger, evaluate(), None)
    for (before,_), (after,_) in zip(baseline, final, strict=True):
        assert before.identity == after.identity
        assert all(before.conditions[k] == after.conditions[k] for k in "MLX")
    return dict(offered=len(offered), admitted=len(admitted), dispatched=len(dispatched),
                before={c.identity.partition("@")[2] for c,_ in baseline if c.conditions["B"]=="supported"},
                after={c.identity.partition("@")[2] for c,_ in final if c.conditions["B"]=="supported"})


def project(path, *, include_bindings=False, include_description_replay=False):
    tools = KubernetesTools(str(path))
    ledger = EvidenceLedger(path.parents[1].name)

    def observe(name, args):
        with redirect_stdout(StringIO()):
            raw = getattr(tools, name)(**args)
        ledger.append(SimpleNamespace(step_id=len(ledger.entries)+1, action_name=name,
                      action_input=args, observation=str(raw), error=None))

    def candidates():
        return {(r["fault_object"], r["root_cause"])
                for r in performance_proposals(ledger, observable=True)}

    observe("GetAlerts", {})
    before = candidates()
    offers = placement_offers(ledger)
    for offer in offers:
        observe(offer["tool"], offer["arguments"])
    after = candidates()
    assert before <= after
    displayed = {n for q in diagnostic_questions(ledger) if "node_comparison" in q
                 for n in q["node_comparison"]["origins"]}
    assert {n for n, _ in after - before} <= displayed
    result = before, after, len(offers)
    if include_bindings:
        result = (*result, *node_bindings(ledger, after))
    if include_description_replay:
        result = (*result, replay_node_descriptions(path, ledger, after))
    return result


def main():
    cohort = Path("boutique/performance")
    runs = {p.name:project(p, include_bindings=True, include_description_replay=True) for p in sorted((ROOT / "benchmark" / cohort).iterdir())
            if (p / "tool_cache.json").is_file()}
    assert runs
    summary = defaultdict(lambda: dict(cases=0, reads=0, hits_before=0, hits_after=0,
                                       proposals_before=0, proposals_after=0))
    from collections import Counter
    bindings = Counter()
    descriptions = Counter()
    for name, (before, after, reads, old, new, described) in runs.items():
        label = ROOT / "process-label" / cohort / name / "milestone.json"
        truth = json.loads(label.read_text(encoding="utf-8"))["result"]
        pair = (truth["fault_object"], truth["root_cause"])
        for key in ("offered", "admitted", "dispatched"):
            descriptions[key] += described[key]
        assert described["before"] == new
        descriptions["newly_bound_nodes"] += len(described["after"] - new)
        if pair[0].startswith("node/"):
            descriptions["target_bound_before_descriptions"] += int(pair[0] in new)
            descriptions["target_bound_after_descriptions"] += int(pair[0] in described["after"])
            descriptions["cases_with_other_bound_nodes"] += int(bool(described["after"] - {pair[0]}))
            bindings["node_cases"] += 1
            bindings["target_bound_before"] += int(pair[0] in old)
            bindings["target_bound_after"] += int(pair[0] in new)
            bindings["cases_with_other_bound_nodes"] += int(bool(new - {pair[0]}))
        else:
            bindings["non_node_cases_with_bound_nodes"] += int(bool(new))
        for group in ("all", pair[1]):
            row = summary[group]
            row["cases"] += 1
            row["reads"] += reads
            row["hits_before"] += int(pair in before)
            row["hits_after"] += int(pair in after)
            row["proposals_before"] += len(before)
            row["proposals_after"] += len(after)
    print("Candidate coverage only. Placement offers replayed directly, no model or JRA.")
    print(json.dumps(summary, indent=2, sort_keys=True))
    print("B only, never evidence of a network mechanism:", json.dumps(bindings, sort_keys=True))
    print("Registered node description capability replay, NOT live policy or JRA:",
          json.dumps(descriptions, sort_keys=True))


if __name__ == "__main__":
    main()
