"""Recompute paired rounds and within-case changes from redacted data. No network, SDK or labels."""
from collections import Counter
from pathlib import Path
import json
import math
from statistics import mean


def check(ok, label):
    if not ok:
        raise ValueError(label)


def summarize(data, plan, number=1):
    first = plan["rounds"][number - 1]
    study = first["study"]
    order = [(r["case"], a) for r in study["assignments"] for a in r["arms"]]
    rows = data["rows"]
    check(data["study"] == study["plan_id"] and data["source"] == study["code_revision"]
          and data["stage"] == f"119.{number}" and first["round"] == number, "Frozen round")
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


def crossover(first, second, plan):
    rounds = [summarize(d, plan, i) for i, d in enumerate((first, second), 1)]
    left, right = [r["study"] for r in plan["rounds"]]
    check(first["run"] != second["run"] and first["batch"] != second["batch"]
          and first["source"] == second["source"], "Not separate executions of one version")
    check(all(a == dict(b, arms=b["arms"][::-1]) for a, b in
              zip(left["assignments"], right["assignments"], strict=True)), "Crossover mismatch")
    cases = [r["case"] for r in left["assignments"]]
    arms = left["arms"]
    check(len(set(cases)) == 6 and arms == ["native_baseline","native_cdea"], "Wrong cohort")
    index = {(i,r["case"],r["arm"]):r for i,d in enumerate((first, second),1) for r in d["rows"]}
    keys = list(first["metrics"][arms[0]])
    totals, metrics, repeat, paired = {}, {}, {}, {}
    for arm in arms:
        totals[arm] = {k:round(sum(r["totals"][arm][k] for r in rounds), 2)
                       for k in rounds[0]["totals"][arm]}
        metrics[arm] = {k:mean(mean(index[i,c,arm]["metrics"][k] for i in (1,2)) for c in cases)
                        for k in keys}
        counts = Counter()
        for c in cases:
            prev, curr = index[1,c,arm], index[2,c,arm]
            flags = curr["repeat"]
            check(flags["initial_prompt_equal"] is True, "Changed initial input")
            check(all(type(flags[k]) is bool for k in ("object_equal","mechanism_equal")), "Missing top pick")
            counts["changed_object"] += not flags["object_equal"]
            counts["changed_mechanism"] += not flags["mechanism_equal"]
            counts["changed_top"] += not (flags["object_equal"] and flags["mechanism_equal"])
            counts["changed_JRA"] += prev["metrics"]["JRA"] != curr["metrics"]["JRA"]
            counts["first_reply_changed"] += flags["first_raw_difference"] == 1
            counts["token_abs_change"] += abs(prev["tokens"] - curr["tokens"])
        repeat[arm] = dict(counts)
    for c in cases:
        pairs = [(index[i,c,arms[0]], index[i,c,arms[1]]) for i in (1,2)]
        by_metric = {k:mean(b["metrics"][k] - a["metrics"][k] for a,b in pairs) for k in keys}
        paired[c] = dict(mean_delta=by_metric, token_delta=[b["tokens"]-a["tokens"] for a,b in pairs],
                         tool_delta=[b["tools"]-a["tools"] for a,b in pairs],
                         correct=[[a["metrics"]["JRA"], b["metrics"]["JRA"]] for a,b in pairs])
    delta = {k:mean(paired[c]["mean_delta"][k] for c in cases) for k in keys}
    for k in keys:
        check(math.isclose(delta[k], metrics[arms[1]][k]-metrics[arms[0]][k], abs_tol=1e-10), k)
    return dict(rounds=rounds, metrics=metrics, totals=totals, repeat=repeat, paired=paired,
                case_weighted_delta=delta, complete_cases=len(cases))


if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[1]/"experiments/results"
    inputs = [json.loads((folder/(key+".json")).read_bytes())
              for key in ("NATIVE119_1", "NATIVE119_2", "PAIRED119")]
    result = crossover(*inputs)
    published = json.loads((folder/"CROSSOVER119.json").read_bytes())
    check(result == published, "Published paired summary drift")
    print(json.dumps(result, sort_keys=True, indent=2))
