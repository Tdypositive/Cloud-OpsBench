"""Summarize frozen feedback JSONL without labels or model calls."""
from collections import Counter, defaultdict
import json
import sys


def summarize(rows):
    groups = defaultdict(Counter)
    for row in rows:
        actions = [a for frame in row["frames"] for a in frame["automatic"]]
        for group in ("all", row["case"].split("/")[0]):
            c = groups[group]
            for i, a in enumerate(actions):
                if a["effect"]["outcome"] != "no_tracked_diagnostic_effect":
                    continue
                successors = [b for b in actions[i+1:] if a["ref"] in b["basis"]["refs"]]
                c["untracked_with_later_basis_reference" if successors else "untracked_without_later_basis_reference"] += 1
                c["untracked_with_progress_successor"] += any(
                    b["effect"]["outcome"] != "no_tracked_diagnostic_effect" for b in successors)
                c["untracked_with_verified_contract_successor"] += any(
                    (b["basis"]["contract"] or {}).get("basis_status") == "observed_before_action"
                    for b in successors)
        for frame in row["frames"]:
            mode = frame["decision"]["mode"]
            reason = frame["decision"].get("reason", "unknown")
            native = (frame["native_effect"] or {}).get("outcome", "missing")
            automatic = frame["automatic"]
            for group in ("all", row["case"].split("/")[0]):
                c = groups[group]
                c["prefixes"] += 1
                c["mode:" + mode] += 1
                c["reason:" + reason] += 1
                c["native:" + native] += 1
                c["actual_intervention:" + mode] += bool(automatic)
                c["native_then_intervention:" + native] += bool(automatic)
                c["no_tracked_effect_only_prefix"] += bool(automatic) and all(
                    a["effect"]["outcome"] == "no_tracked_diagnostic_effect" for a in automatic)
                for a in automatic:
                    c["automatic"] += 1
                    c["tool_effect:" + a["tool"] + ":" + a["effect"]["outcome"]] += 1
                for i, a in enumerate(automatic):
                    if a["effect"]["outcome"] == "no_tracked_diagnostic_effect":
                        later = automatic[i+1:]
                        c["no_effect_position:" + a["tool"] + ":" + ("followed_by_progress" if any(x["effect"]["outcome"] != "no_tracked_diagnostic_effect" for x in later) else "no_later_progress")] += 1
                for a in automatic:
                    c["automatic_after:" + native + ":" + a["effect"]["outcome"]] += 1
    return groups


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as source:
        rows = [json.loads(line) for line in source]
    assert len(rows) == len({r["case"] for r in rows}) == 292
    for group, counts in sorted(summarize(rows).items()):
        print(group, json.dumps(counts, sort_keys=True))
