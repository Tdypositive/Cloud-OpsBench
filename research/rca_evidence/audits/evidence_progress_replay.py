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


def project(path):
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
    return before, after, len(offers)


def main():
    cohort = Path("boutique/performance")
    runs = {p.name:project(p) for p in sorted((ROOT / "benchmark" / cohort).iterdir())
            if (p / "tool_cache.json").is_file()}
    assert runs
    summary = defaultdict(lambda: dict(cases=0, reads=0, hits_before=0, hits_after=0,
                                       proposals_before=0, proposals_after=0))
    for name, (before, after, reads) in runs.items():
        label = ROOT / "process-label" / cohort / name / "milestone.json"
        truth = json.loads(label.read_text(encoding="utf-8"))["result"]
        pair = (truth["fault_object"], truth["root_cause"])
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


if __name__ == "__main__":
    main()
