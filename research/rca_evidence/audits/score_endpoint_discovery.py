"""Post-hoc scoring for two frozen verify_deferred_inventory.py outputs.

Each arm replays the same reference observations. The snapshot proposals
are probed separately. No model response or final acceptance is simulated.
"""
from collections import Counter
import json
import sys

from verify_deferred_inventory import load, rc, si
from evaluation import prediction_scores, load_ground_truth


def metrics(row, gt):
    calls = row["trace"]["reads"]
    result = Counter(reads=len(calls), chars=sum(x["chars"] for x in calls))
    accepted = set()
    for h, item in row["probes"].items():
        state = item["first"]
        correct = bool(prediction_scores([si.proposal(h)], gt)["JRA"])
        group = "correct" if correct else "wrong"
        result[group] += 1
        if correct:
            for axes in ("B", "BM", "BML"):
                if all(state["conditions"][h][k] == "supported" for k in axes):
                    result[axes] = 1
        if state["decision"]["qualified"]:
            result[group + "_qualified"] += 1
            accepted.add(h)
        if state["decision"]["move"] == "repair":
            dest = si.proposal(state["decision"]["repair"])
            result["repair"] += 1
            result["repair_to_correct"] += bool(prediction_scores([dest], gt)["JRA"])
    return result, accepted


def score(before, after):
    assert before.keys() == after.keys()
    totals, old, new = Counter(), Counter(), Counter()
    for case, row in before.items():
        family, number = case.split("/")
        gt = load_ground_truth(rc.ROOT / "process-label/boutique" / family, number)
        a, original = metrics(row, gt)
        b, current = metrics(after[case], gt)
        totals[family] += 1
        totals["changed"] += row != after[case]
        totals["lost_qualifications"] += len(original - current)
        totals["gained_qualifications"] += len(current - original)
        totals["extra_reads"] += b["reads"] - a["reads"]
        totals["extra_chars"] += b["chars"] - a["chars"]
        if family == "service":
            old.update(a)
            new.update(b)
        else:
            assert row == after[case], case
    print("ROUTE_DELTA", json.dumps(totals, sort_keys=True))
    print("SERVICE_BEFORE", json.dumps(old, sort_keys=True))
    print("SERVICE_AFTER", json.dumps(new, sort_keys=True))
    assert not totals["lost_qualifications"] and not new["wrong_qualified"]
    assert new["repair_to_correct"] == new["repair"]
    assert new["correct_qualified"] > old["correct_qualified"]


if __name__ == "__main__":
    a, b = map(load, sys.argv[1:])
    assert len(a) == 292
    score(a, b)
