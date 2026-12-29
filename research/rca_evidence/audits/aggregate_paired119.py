"""Recompute round-one paired summaries from redacted data. No network, SDK or labels."""
from collections import Counter
from pathlib import Path
import json
import math
from statistics import mean


def check(ok, label):
    if not ok:
        raise ValueError(label)


def summarize(data, plan):
    first = plan["rounds"][0]
    study = first["study"]
    order = [(r["case"], a) for r in study["assignments"] for a in r["arms"]]
    rows = data["rows"]
    check(data["study"] == study["plan_id"] and data["source"] == study["code_revision"]
          and data["stage"] == "119.1" and first["round"] == 1, "Frozen round")
    check([(r["case"], r["arm"]) for r in rows] == order and len(set(order)) == 12, "Pair order")
    cases = [r["case"] for r in study["assignments"]]
    check(set(data["pairs"]) == set(cases), "Missing case")
    groups = {}
    for arm in study["arms"]:
        selected = [r for r in rows if r["arm"] == arm]
        for r in selected:
            check(r["status"] == "accept" and r["calls"] == len(r["actions"]) <= 40
                  and r["tokens"] == r["output"] + r["prompt"] <= r["debit"]
                  and r["extra"] == len(r["audit"]["auto"])
                  and r["tools"] == len(r["audit"]["frames"]) <= 40,
                  "Cost, submission or tool count")
        for k, v in data["metrics"][arm].items():
            check(math.isclose(mean(r["metrics"][k] for r in selected), v, abs_tol=1e-10), k)
        totals = {k:sum(r[k] for r in selected) for k in
                  ("tools", "extra", "calls", "prompt", "output", "tokens", "debit")}
        offers = [o for r in selected for o in r["audit"]["offers"]]
        totals.update(seconds=round(sum(r["seconds"] for r in selected), 2),
                      offers=len(offers), immediate=sum(o["match"] == o["request"] for o in offers),
                      later=sum(o["match"] is not None and o["match"] > o["request"] for o in offers),
                      unmatched=sum(o["match"] is None for o in offers),
                      correct=sum(r["metrics"]["JRA"] for r in selected))
        groups[arm] = totals
    acc = data["account"]
    check(sum(g["calls"] for g in groups.values()) == acc["requests"] <= first["request_limit"]
          and sum(g["debit"] for g in groups.values()) == acc["charged"] <= acc["peak"] <= first["batch_cap"]
          and acc["open"] == 0, "Batch settlement")
    index = {(r["case"],r["arm"]):r for r in rows}
    transitions, deltas = Counter(), {}
    for c in cases:
        a, b = [index[c,arm] for arm in study["arms"]]
        transitions[str(int(a["metrics"]["JRA"]))+"->"+str(int(b["metrics"]["JRA"]))] += 1
        deltas[c] = b["tokens"] - a["tokens"]
    return dict(totals=groups, transitions=dict(transitions), token_delta=deltas,
                metrics=data["metrics"], account=acc)


if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[1]/"experiments/results"
    data, plan = [json.loads((folder/(name+".json")).read_bytes()) for name in ("NATIVE119_1","PAIRED119")]
    print(json.dumps(summarize(data, plan), sort_keys=True, indent=2))
