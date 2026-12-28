"""Offline diagnosis of held local scheduling candidates.

Freeze with 'python placement_gate_probe.py > held.jsonl', then use
'python placement_gate_probe.py held.jsonl' for post-hoc label matching.
The optional same-node history check is isolated after gate assessment.
It cannot select a cause or change any finding.
"""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys

from replay_link_context import ROOT, build_tool_registry, create_k8s_tools, replay
from asrs_bounded import graded_decide
from asrs_competition_plan import competition_gaps
from asrs_scheduling import CORDON
from asrs_snapshot import evaluate_snapshot_candidates
from cdea_node_history import opportunity, node_history


def inspect_case(path):
    directory = ROOT / "benchmark/boutique/scheduling" / path.parent.name
    registry = build_tool_registry(create_k8s_tools(str(directory), system="boutique", fault_category="scheduling"))
    records = []

    def inspect(ledger):
        for candidate, _ in ledger.evaluated:
            if candidate.scope != "snapshot" or not all(candidate.conditions[k] == "supported" for k in "BML"):
                continue
            h = candidate.identity
            cause, target = h.split("@", 1)
            proposal = dict(root_cause=cause, fault_object=target)
            ev = evaluate_snapshot_candidates(ledger, [proposal], ledger.component, ledger.rules, observable=True)
            gate = graded_decide(ev, proposed=h, format_valid=True, observable=True)
            if gate["decision"] == "accept":
                continue
            report = competition_gaps(ev, h, ledger, registry, set(), include_material=True,
                                      include_capture_context=True, material_only=True)
            assessed = graded_decide(ev, proposed=h, format_valid=True, observable=True, competition=report)
            info = ev[0][1]
            predicates = info.get("captured_placement_predicates") or {}
            domain = set(predicates.get("nodes", ()))
            blocks = predicates.get("blocked", {})
            lead = set(blocks.get(cause, ()))
            cordon = set(blocks.get(CORDON, ()))
            joint = (bool(domain) and cause != CORDON and lead < domain and cordon < domain
                     and (lead | cordon) == domain)
            status = "not_offered"
            offer = opportunity(ledger, registry)
            if offer and offer["scope"] == info.get("competition_scope_key"):
                wire = offer["wire"]
                with redirect_stdout(StringIO()):
                    raw = registry[wire["tool"]]._run(**wire["arguments"])
                status = node_history(raw, offer["node"])["status"]
            records.append(dict(proposal=proposal, joint=joint, history=status,
                                contributes=bool(assessed.get("contributing_constraints")),
                                qualified_after_report=assessed["decision"] == "accept",
                                has_certificate=bool(assessed.get("bounded_certificate"))))

    replay(json.loads(path.read_bytes())["diagnostic_trace"], registry, "boutique", True, observe=inspect)
    return dict(case=path.parent.name, held=records)


def score(path):
    from evaluation import load_ground_truth, prediction_scores
    raw = path.read_bytes()
    print("FROZEN_PLACEMENT", sha256(raw).hexdigest(), flush=True)
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == len({r["case"] for r in rows}) == 164
    counts = Counter()
    for row in rows:
        gt = load_ground_truth(ROOT / "process-label/boutique/scheduling", row["case"])
        for entry in row["held"]:
            matched = bool(prediction_scores([entry["proposal"]], gt)["JRA"])
            key = {k:v for k,v in entry.items() if k != "proposal"}
            key.update(proposed_cause=entry["proposal"]["root_cause"], label_cause=gt["root_cause"])
            counts[json.dumps(dict(key, matched=matched), sort_keys=True)] += 1
    for key, n in sorted(counts.items()):
        print("HELD_PLACEMENT", n, key)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        score(Path(sys.argv[1]))
    else:
        root = ROOT / "golden-trajectory/boutique/scheduling"
        for path in sorted(root.glob("*/path1.json"), key=lambda p: int(p.parent.name)):
            print(json.dumps(inspect_case(path), sort_keys=True))
