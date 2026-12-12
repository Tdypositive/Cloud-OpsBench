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


def project(path, *, include_bindings=False):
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
    return (*result, *node_bindings(ledger, after)) if include_bindings else result


def main():
    cohort = Path("boutique/performance")
    runs = {p.name:project(p, include_bindings=True) for p in sorted((ROOT / "benchmark" / cohort).iterdir())
            if (p / "tool_cache.json").is_file()}
    assert runs
    summary = defaultdict(lambda: dict(cases=0, reads=0, hits_before=0, hits_after=0,
                                       proposals_before=0, proposals_after=0))
    from collections import Counter
    bindings = Counter()
    for name, (before, after, reads, old, new) in runs.items():
        label = ROOT / "process-label" / cohort / name / "milestone.json"
        truth = json.loads(label.read_text(encoding="utf-8"))["result"]
        pair = (truth["fault_object"], truth["root_cause"])
        if pair[0].startswith("node/"):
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


if __name__ == "__main__":
    main()
