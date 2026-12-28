"""Phase 69: fixed-input timing and token audit. No calls, labels or answer repair."""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
from statistics import median

from blind_node_review import dump
from blind_three_main import inputs, ledger, MODEL, RESERVE
from blind_three_continuation import archive, read_batch, check_history
from blind_three_timing import HISTORY, elapsed, history
from branch_ledger import SELECT, digest, need, paths
from overnight_budget import billed_tokens

HOME = Path(__file__).resolve().parents[1]
HISTORICAL = [
    (59, "d1bb292eb499658414085d8bbed2045045015dcd", "experiments/results/BLIND_EVENT_RESULTS.json", 28),
    (60, "2f9a70e1eaa8032a1dad9e8268fce6454697c9dc", "experiments/results/BLIND_EVENT_REPEAT_RESULTS.json", 24),
]
TAIL = "fafbd746a182c409b07a7fe20027253d492df6887b35aecff3f8363632345a32"
METRICS = ("seconds", "prompt", "completion", "reasoning", "remainder",
           "answer_bytes", "provider", "ledger")


def metrics(item, event, duration):
    """Only consume usage and the size of the final answer. Do not inspect reasoning text."""
    usage = item["usage"]
    debit = billed_tokens(usage)
    need(item["model"] == MODEL and item["id"] and digest([MODEL, item["id"]]) == event["receipt"]
         and debit and debit == event["debit"] and event["kind"] == "settle"
         and type(duration) is int and duration >= 0, "Unverified observation")
    choices = item["choices"]
    need(len(choices) == 1 and choices[0]["finish_reason"] == "stop", "Unexpected termination")
    text = choices[0]["message"]["content"]
    thought = usage["completion_tokens_details"]["reasoning_tokens"]
    total = usage["completion_tokens"]
    need(isinstance(text, str) and text and 0 <= thought <= total, "Unexpected token breakdown")
    return dict(seconds=duration, prompt=usage["prompt_tokens"], completion=total,
                reasoning=thought, remainder=total-thought, answer_bytes=len(text.encode()),
                provider=usage["total_tokens"], ledger=debit)


def gather(tmp, doc, phase, start, end, pid, slots):
    steps = list(history(start, end, pid))
    events = [e for e, _ in steps]
    need([e for e in doc["events"] if e["plan"] == pid] == events, "History changed")
    timed = elapsed(slots, steps)
    settled = [e for e in events if e["kind"] == "settle"]
    raw = archive(tmp/f"event{phase}.tar.gz", pid, doc["opening"], settled)
    need(sum(t is not None for _, t in timed) == len(raw), "Unexpected receipt count")
    rows = {}
    for i, (item, event) in enumerate(zip(raw, settled, strict=True)):
        key = slots[i][3]
        need(event["index"] == i and event["request"] == key and key not in rows, "Duplicate or misplaced")
        rows[key] = metrics(item, event, timed[i][1])
    return rows


def distribution(seq):
    return dict(min=min(seq), median=median(seq), max=max(seq))


def summary(rows):
    need(rows, "Empty panel")
    result = {k: distribution([r[k] for r in rows]) for k in METRICS}
    result.update(n=len(rows), above_16384=sum(r["completion"] > 16384 for r in rows),
                  totals={k: sum(r[k] for r in rows) for k in METRICS})
    return result


def paired(first, second):
    """Difference is second minus first. Match by exact block or exact request."""
    keys = sorted(first.keys() & second.keys())
    need(keys, "No pairs")
    result = dict(n=len(keys))
    for k in METRICS:
        differences = [second[key][k] - first[key][k] for key in keys]
        result[k] = dict(distribution(differences), positive=sum(d > 0 for d in differences),
                         ties=differences.count(0), total=sum(differences),
                         absolute_median=median(map(abs, differences)))
    return result


def concordance(rows):
    """Descriptive pair counts only. Comparisons share rows."""
    out = {}
    for field in ("reasoning", "prompt", "remainder", "answer_bytes"):
        tally = Counter()
        for i, a in enumerate(rows):
            for b in rows[:i]:
                v = (a[field]-b[field])*(a["seconds"]-b["seconds"])
                tally["same" if v > 0 else "opposite" if v < 0 else "tie"] += 1
        out[field] = tally
    return out


def panel(slots, requests, data):
    by_arm = defaultdict(dict)
    lengths = defaultdict(list)
    need(len(slots) == len(requests) == 66 and len(data) == 16, "Unexpected panel size")
    for i, ((row, arm, _, key), req) in enumerate(zip(slots, requests, strict=True), 1):
        need(digest(req) == key and req["max_tokens"] == 16384 and req["model"] == MODEL,
             "Payload changed")
        need((key in data) == (i <= 18 and i not in (13, 18)), "Missingness changed")
        if arm == "C":
            label = "pending" if i > 18 else "settled" if key in data else "timeout"
            lengths[label].append(len(req["messages"][0]["content"].encode()))
        if key in data:
            block = row["prefix"]
            need(block not in by_arm[arm], "Duplicate arm")
            by_arm[arm][block] = data[key]
    need(set(by_arm) == set("ABC") and by_arm["A"].keys() == by_arm["B"].keys()
         and by_arm["C"].keys() < by_arm["A"].keys() and len(by_arm["C"]) == 4, "Pairing changed")
    first = {a: {k: rows[k] for k in by_arm["C"]} for a, rows in by_arm.items()}
    return dict(arms={a: summary(list(rows.values())) for a, rows in by_arm.items()},
                complete={a: summary(list(rows.values())) for a, rows in first.items()},
                paired={b+"_minus_"+a: paired(by_arm[a], by_arm[b]) for a,b in ("AB", "AC", "BC")},
                within_arm={a: concordance(list(rows.values())) for a, rows in by_arm.items()},
                C_prompt_bytes={k: dict(distribution(v), n=len(v)) for k,v in lengths.items()},
                all=concordance(list(data.values())))


def prior_runs(tmp, doc, act):
    batches = []
    for phase, start, file, count in HISTORICAL:
        ref = json.loads((HOME/file).read_bytes())
        pid = ref["plan"]
        a = json.loads((Path(paths(SELECT))/"approvals"/(pid+".json")).read_bytes())
        claim = next(e for e in doc["events"] if e["plan"] == pid)
        need(act["authorized_plans"][pid]["approval_sha256"] == digest(a) and claim["approval"] == a
             and a["timeout"] == 300 and a["model"] == MODEL and a["calls"] == count
             and str(ref["run"]) == claim["run"] and claim["kind"] == "claim", "Wrong control")
        slots = [(None, "A", None, key) for key in a["slots"]]
        rows = gather(tmp, doc, phase, start, ref["journal_commit"], pid, slots)
        need(len(rows) == count, "Historical sample drift")
        batches.append(rows)
    before, after = batches
    need(after.keys() <= before.keys(), "Not exact repeats")
    return before, after


def main():
    tmp = Path(os.environ["RUNNER_TEMP"])
    slots, _, requests = inputs(tmp/"saved.tar.gz")
    act, doc, balance = ledger()
    check_history(doc["events"])
    baseline = json.loads((HOME/"experiments/results/THREE_ARM_CONTINUATION.json").read_bytes())
    data = {}
    for phase, start, end, pid in HISTORY:
        part = slots if phase == 66 else slots[13:]
        _, stats = read_batch(tmp, act, doc, part, phase)
        name = "prior" if phase == 66 else "suffix"
        need(stats == baseline["results"]["accounting"][name], "Published totals changed")
        records = gather(tmp, doc, phase, start, end, pid, part)
        need(not data.keys() & records.keys(), "Duplicate settlement")
        data.update(records)
    report = panel(slots, requests, data)
    for arm, values in report["arms"].items():
        prior = baseline["confirmed_by_arm"][arm]
        need(all(prior[key] == values["totals"][k] for key,k in
                 (("input","prompt"),("output","completion"),("provider","provider"),("ledger","ledger")))
             and prior["n"] == values["n"], "Arm totals changed")
    before, after = prior_runs(tmp, doc, act)
    current = {key: data[key] for _,arm,_,key in slots[:18] if arm == "A"}
    controls = dict(exact_repeat=paired(before, after), A_vs_59=paired(before, current),
                    A_vs_60=paired(after, current), historical=concordance([*before.values(), *after.values()]))
    tail = [s[3] for s in slots[18:]]
    need(digest(tail) == TAIL and balance["open_new"] == 2*RESERVE
         and not set(tail) & {e["request"] for e in doc["events"] if e["kind"] == "reserve"
                              and e["plan"] in {p[3] for p in HISTORY}}, "Remaining slots or holds changed")
    for section, value in dict(report, controls=controls, remaining=dict(payloads=TAIL,
                               calls=len(tail), historical_overlap=len(set(tail) & before.keys()),
                               held=balance["open_new"], new_calls=0)).items():
        print("AUDIT69", section, dump(value))


if __name__ == "__main__":
    main()
