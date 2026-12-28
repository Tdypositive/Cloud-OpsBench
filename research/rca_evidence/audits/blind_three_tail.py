"""Phase 69 simulation on the fixed remaining schedule. No model or ledger writes."""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
from statistics import median

from blind_node_review import dump
from blind_three_continuation import check_history, read_batch, PID, NEW
from blind_three_latency import TAIL, HOME
from blind_three_main import ledger, inputs as original, PAYLOADS, RESERVE
from branch_ledger import need, digest

SNAPSHOT = "053cdc2198ecc38a47557568d844433a75736ad6ac175465cb6a69c8de0fd3f9"
BOUND = 4_000_000  # hypothetical sensitivity point only, not an authorization


def remaining(slots, bank, requests, events, held):
    keys = list(map(digest, requests))
    need(len(slots) == len(bank) == len(keys) == len(set(keys)) == 66 and digest(keys) == PAYLOADS
         and keys == [s[3] for s in slots] and [k for k,_ in bank] == [s[2] for s in slots]
         and all(s[0]["kind"] == "target" for s in slots), "Incorrect main panel")
    need(held == 2*RESERVE and digest(events) == SNAPSHOT, "Unexpected ledger state")
    reserved = [e["request"] for e in events if e["plan"] in (PID, NEW) and e["kind"] == "reserve"]
    need(reserved == keys[:18] and digest(keys[18:]) == TAIL, "Unverified boundary")
    for i in range(18, 66, 3):
        block = slots[i:i+3]
        need({s[1] for s in block} == set("ABC") and len({s[0]["prefix"] for s in block}) == 1,
             "Incomplete group")
    return slots[18:], bank[18:], requests[18:]


def verify(archive):
    slots, bank, reqs = original(archive)
    act, doc, balance = ledger()
    check_history(doc["events"])
    ref = json.loads((HOME/"experiments/results/THREE_ARM_CONTINUATION.json").read_bytes())
    for phase, part, name in ((66, slots, "prior"), (68, slots[13:], "suffix")):
        _, stats = read_batch(archive.parent, act, doc, part, phase)
        need(stats == ref["results"]["accounting"][name], "Unexpected history")
    tail = remaining(slots, bank, reqs, doc["events"], balance["open_new"])
    return tail, slots, doc["events"]


def inputs(archive):
    return verify(archive)[0]


def simulate(charges, cap, timeout_at=None):
    """Indices start at 1 within the tail. Reservations always precede settlement."""
    settled = debit = peak = held = 0
    stop = "complete"
    for i, charge in enumerate(charges, 1):
        need(type(charge) is int and 0 < charge <= RESERVE, "Bad simulation amount")
        if debit + RESERVE > cap:
            stop = "cap"
            break
        peak = max(peak, debit + RESERVE)
        if i == timeout_at:
            stop, held = "timeout", RESERVE
            break
        debit += charge
        settled += 1
    return dict(settled=settled, debit=debit, peak=peak, held=held, stop=stop)


def main():
    (tail, _, _), slots, events = verify(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz")
    costs = defaultdict(list)
    by_key = {s[3]: s[1] for s in slots}
    for e in events:
        if e["plan"] in (PID, NEW) and e["kind"] == "settle":
            costs[by_key[e["request"]]].append(e["debit"])
    need({k:len(v) for k,v in costs.items()} == dict(A=6, B=6, C=4), "Missing observations")
    arm_high = [max(costs[s[1]]) for s in tail]
    arm_median = [round(median(costs[s[1]])) for s in tail]
    trials = [simulate(arm_high, BOUND, i) for i in range(1,49)]
    need(all(t["stop"] == "timeout" and t["settled"] == i and t["held"] == RESERVE
             and t["peak"] <= BOUND for i,t in enumerate(trials)), "Hold or cap mismatch")
    out = dict(count=len(tail), cases=len({s[0]["case"] for s in tail}), by_arm=Counter(s[1] for s in tail),
               batch_bound_scenario=BOUND, arm_high=simulate(arm_high, BOUND),
               arm_median=simulate(arm_median, BOUND), global_high=simulate([max(arm_high)]*48, BOUND),
               pre_last_max=BOUND-RESERVE, tested_interruptions=len(trials), calls_sent=0)
    print("AUDIT69 simulation", dump(out))


if __name__ == "__main__":
    main()
