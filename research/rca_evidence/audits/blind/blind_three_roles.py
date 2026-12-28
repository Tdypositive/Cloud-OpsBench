"""Offline-only explanation audit. Never edit or rank a candidate or answer.

Build membership signatures before loading labels. Use official CA/FA/JRA
only on the evaluation side. Do not infer that membership establishes cause.
"""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import sys

from adapters import REPO
from blind_event_evidence import orders
from blind_node_review import dump
from blind_three_arm import parse, case_mean
from blind_three_outcomes import headroom
from blind_three_partial import partial, prefix
from blind_three_suffix import original
from branch_ledger import need


def prepare(row):
    candidates = row["body"]["candidates"]
    ids = {p["id"]: p for p in candidates}
    groups = row["audit"].groups
    need(len(ids) == len(candidates) and ids.get(row["lead"]["id"]) == row["lead"]
         and groups and all(len(set(g)) == len(g) >= 2 and set(g) <= ids.keys() for g in groups),
         "Unbound group or draft")
    # Equality is invariant to group ordering and bijections of candidate IDs.
    roles = {k: frozenset(frozenset(g) for g in groups if k in g) for k in ids}
    return ids, roles


def assess(row, view, scores):
    ids, roles = view
    grades = {k: scores(row["case"], p) for k, p in ids.items()}
    correct = {k for k, g in grades.items() if g["JRA"]}
    need(correct and all(bool(g["JRA"]) == bool(g["CA"] and g["FA"]) for g in grades.values()),
         "Candidate ceiling or component scoring changed")
    lead = row["lead"]["id"]
    flags = Counter(n=1, groups=len(row["audit"].groups), candidates=len(ids),
                    correct_ids=len(correct), in_group=int(any(roles[k] for k in correct)),
                    any_rival_same_membership=int(any(roles[x] == roles[y]
                                                     for x in correct for y in ids.keys()-correct)),
                    any_wrong_in_correct_group=int(any(roles[x] & roles[y]
                                                      for x in correct for y in ids.keys()-correct)))
    def profile(key):
        s = grades[key]
        if key in correct:
            return "right"
        return "mechanism_only_wrong" if s["CA"] else "object_only_wrong" if s["FA"] else "both_wrong"
    flags[profile(lead)] += 1
    if lead not in correct:
        flags["wrong_lead"] += 1
        flags["lead_shares_group"] += int(any(roles[lead] & roles[k] for k in correct))
        flags["lead_same_membership"] += int(any(roles[lead] == roles[k] for k in correct))
    return flags, {k: profile(k) for k in ids}


def audit(rows, views, slots, replies, scores):
    cells, profiles = defaultdict(list), {}
    for row, view in zip(rows, views, strict=True):
        counts, profile = assess(row, view, scores)
        profiles[row["prefix"]] = profile
        name = "ordered" if orders(row["body"]["observations"][-1]) else "empty"
        for key in ("all", name):
            cells[key].append((row, counts))
    totals = {}
    for name, values in cells.items():
        numbers = Counter()
        for _, flags in values:
            numbers.update(flags)
        totals[name] = dict(numbers, cases=len({r["case"] for r, _ in values}),
            case_group_ceiling=case_mean((r, f["in_group"]) for r, f in values),
            case_membership_ambiguous=case_mean((r, f["any_rival_same_membership"]) for r, f in values))
    observed = defaultdict(Counter)
    texts = {reply["prompt_sha256"]: reply["text"] for reply in replies}
    for row, arm, key, _ in slots:
        if key not in texts:
            continue
        choice = parse(row, arm, texts[key])
        outcome = profiles[row["prefix"]].get(choice["choice"], choice["status"])
        observed[arm][outcome] += 1
        if arm == "C" and choice.get("direction") == "verified":
            observed["C_direction_verified"][outcome] += 1
    return dict(panel=totals, received=observed)


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    slots, _, _ = original(tmp/"saved.tar.gz")
    replies, stats = prefix(tmp, slots)
    rows = [r for r, a, *_ in slots if a == "A"]
    views = [prepare(r) for r in rows]
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    labels = {c: load_ground_truth(REPO/"process-label/boutique"/c[0], c[1]) for c in {r["case"] for r in rows}}
    need(len(labels) == 15 and all(v.get("root_cause") and v.get("fault_object")
                                  for v in labels.values()), "Missing label")
    def scores(c, p):
        return prediction_scores([p], labels[c])
    def judge(c, p):
        return bool(scores(c, p)["JRA"])
    home = Path(__file__).resolve().parents[2]
    prior = json.loads((home/"experiments/results/THREE_ARM_FREEZE.json").read_bytes())
    previous = json.loads((home/"experiments/results/THREE_ARM_MAIN_RESULTS.json").read_bytes())
    need(headroom(rows, judge) == prior["headroom"], "Frozen ceiling drift")
    need(dump(dict(partial(slots, replies, judge), accounting=stats)) == dump(previous["results"]),
         "Published results not reproduced")
    print("AUDIT67 roles", dump(audit(rows, views, slots, replies, scores)))


if __name__ == "__main__":
    main()
