"""Score only the frozen, observation-nominated draft probes. No new reads."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "agents/cloudops_skill_agent"))
from evaluation import load_ground_truth, prediction_scores


def tally(row, gt, count):
    a, b = row["prior"], row["reuse"]
    count["cases"] += 1
    count["prefixes"] += b["prefixes"]
    count["inventory_available"] += bool(b["inventory"])
    count["prior_reads"] += len(a["reads"])
    count["reuse_reads"] += len(b["reads"])
    count["changed_read_sequence"] += a["reads"] != b["reads"]
    count["changed_verdicts"] += a["verdicts"] != b["verdicts"]
    count["changed_probes"] += a["probes"] != b["probes"]
    count["changed_visible_set"] += set(a["visible"]) != set(b["visible"])
    count["saved_chars"] += sum(x["chars"] for x in a["reads"]) - sum(x["chars"] for x in b["reads"])
    right, wrong = [], []
    for h, result in b["probes"].items():
        cause, target = h.split("@", 1)
        score = prediction_scores([dict(root_cause=cause, fault_object=target)], gt)
        correct = bool(score["JRA"])
        accepted = result["decision"] == "accept"
        group = "correct" if correct else "wrong"
        count[group] += 1
        count[group + "_accepted"] += accepted
        for stage in ("B", "BM", "BML"):
            if all(k in result["supported"] for k in stage):
                count[group + "_" + stage] += 1
                count[group + "_" + stage + "_accepted"] += accepted
        if "BML" in result["supported"]:
            # An analytic comparator only. Never substitute this for the gate.
            count[group + "_unique_BML"] += result["unique"]
            if not accepted:
                count[group + "_held_BML_material"] += result["material"]
                count[group + "_held_BML_conflict"] += result["conflict"]
                count[group + "_held_BML_" + result["reason"]] += 1
        (right if correct else wrong).append((target, result["supported"], accepted))
    count["no_candidates"] += not b["probes"]
    count["no_matching_candidate"] += not right
    count["any_wrong_accepted"] += any(t[2] for t in wrong)
    count["any_correct_accepted"] += any(t[2] for t in right)
    # Count each case once. Require the exact same object and B on both sides.
    # Never choose a convenient wrong alternative from a larger set.
    for stage in ("B", "BM"):
        targets = {t for t, support, _ in right if all(k in support for k in stage)}
        alternatives = [ok for t, support, ok in wrong if t in targets and all(k in support for k in stage)]
        if alternatives:
            ok = any(ok for t, _, ok in right if t in targets)
            key = "paired_" + stage
            count[key] += 1
            count[key + "_correct_only"] += ok and not any(alternatives)
            count[key + "_any_wrong"] += any(alternatives)
            count[key + "_neither"] += not ok and not any(alternatives)


def score(path):
    raw = path.read_bytes()
    print("FROZEN_SELECTIVITY", sha256(raw).hexdigest(), flush=True)
    totals, seen = {}, set()
    for line in raw.splitlines():
        row = json.loads(line)
        if row["case"] in seen:
            raise ValueError("Duplicate case")
        seen.add(row["case"])
        family, number = row["case"].split("/")
        gt = load_ground_truth(ROOT / "process-label/boutique" / family, number)
        tally(row, gt, totals.setdefault(family, Counter()))
    for family, counts in sorted(totals.items()):
        print("SELECTIVITY", family, json.dumps(counts, sort_keys=True))
    combined = Counter()
    for counts in totals.values():
        combined.update(counts)
    print("SELECTIVITY all", json.dumps(combined, sort_keys=True), flush=True)
    return totals


if __name__ == "__main__":
    counts = score(Path(sys.argv[1]))
    assert {f:c["cases"] for f,c in counts.items()} == dict(service=54, runtime=45, scheduling=164, performance=29)
