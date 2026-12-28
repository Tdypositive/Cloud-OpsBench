"""Offline, locked-prefix description for the interrupted phase 66 run.

No new dispatch, retry or ledger modification. The thirteenth request
remains open and is never treated as an answer or a confirmed debit.
"""
from collections import Counter
import json
import os
from pathlib import Path
import sys
import tarfile

from adapters import REPO
from blind_event_evidence import orders
from blind_node_review import dump
from blind_three_arm import parse, score
from blind_three_main import inputs, RESERVE
from blind_three_outcomes import analyze, readback, headroom
from branch_ledger import need

PID = "4b27dff6dc4780bec3d34225b25ee0ab4625736300e24f943d090d6e62e344b4"
RUN = "51799132983"


def prefix(tmp, slots):
    replies, stats = readback(tmp, slots, PID, RUN)
    need(stats["held"] == RESERVE and stats["saved"] == stats["settled"] == len(replies) == 12
         and stats["reserved"] == 13 and stats["unreserved"] == 53 and stats["cap"] == 4000000
         and stats["debit"] == 397009, "Interrupted run changed")
    with tarfile.open(tmp/"event66.tar.gz", "r:gz") as archive:
        names = [m.name for m in archive.getmembers() if m.isfile() and m.name.startswith("v2-run/receipts/")]
        need(len(names) == 12 and set(names) == {f"v2-run/receipts/{PID}-{i}.json" for i in range(12)},
             "Unexpected receipt file: investigate before scoring")
    need(len({r[0]["prefix"] for r in slots[:12]}) == 4, "Incomplete block")
    return replies, stats


def partial(slots, replies, judge):
    full = analyze(slots, replies, judge)
    answered = slots[:12]
    rows = [r for r, a, *_ in answered if a == "A"]
    observed = score(answered, replies, judge)
    coverage = dict(prefixes=len(rows), cases=len({r["case"] for r in rows}),
                    ordered=sum(bool(orders(r["body"]["observations"][-1])) for r in rows),
                    draft_correct=sum(judge(r["case"], r["lead"]) for r in rows),
                    timeout_arm=slots[12][1],
                    unsent_by_arm=Counter(s[1] for s in slots[13:]))
    by_id = {r["prompt_sha256"]: r["text"] for r in replies}
    for arm in "ABC":
        seen = [s for s in answered if s[1] == arm]
        need(len(seen) == 4 and all(s[2] in by_id for s in seen), "Unexpected answered slots")
        missing = sum(parse(row, arm, by_id[key])["status"] == "missing" for row, _, key, _ in seen)
        need(full["primary"]["target_"+arm]["missing"] == 18+missing, "Missing denominator")
    return dict(full, observed_only=observed, coverage=coverage)


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    need(os.environ["EVENT_PLAN"] == PID and os.environ["EVENT_RUN"] == RUN, "Wrong archive")
    slots, _, _ = inputs(tmp/"saved.tar.gz")
    replies, stats = prefix(tmp, slots)
    print("AUDIT66 accounting", dump(stats), flush=True)
    sys.path.insert(0, str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    rows = [r for r, a, *_ in slots if a == "A"]
    labels = {c: load_ground_truth(REPO/"process-label/boutique"/c[0], c[1]) for c in {r["case"] for r in rows}}
    need(len(labels) == 15 and all(v.get("root_cause") and v.get("fault_object")
                                 for v in labels.values()), "Missing label")
    def judge(c, p):
        return bool(prediction_scores([p], labels[c])["JRA"])
    prior = json.loads((Path(__file__).resolve().parents[2]/"experiments/results/THREE_ARM_FREEZE.json").read_bytes())
    need(prior["headroom"] == headroom(rows, judge), "Frozen ceiling drift")
    for name, value in partial(slots, replies, judge).items():
        print("AUDIT66", name, dump(value))


if __name__ == "__main__":
    main()
