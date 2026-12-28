"""Phase 67. Reconstruct positions 14..66, verifying the original interruption offline."""
from collections import Counter
import os
from pathlib import Path

from blind_node_review import dump
from blind_three_main import inputs as original, ledger, RESERVE, PAYLOADS as ORIGINAL
from blind_three_partial import PID, RUN, prefix
from branch_ledger import digest, need

COUNT = 53
CUT = 13
PAYLOADS = "5bc143faf841b51355dc174d6dec78ef7455d3ca6b9c9d6655d0d41314d3cc40"
SNAPSHOT = "2d0108722d41f9447d475671b0c666ac2dc419efcb74a357faf91686f823d8c2"


def check_schedule(slots, bank, requests, events, held):
    ids = [digest(p) for p in requests]
    need(len(ids) == len(set(ids)) == len(bank) == len(slots) == 66 and digest(ids) == ORIGINAL
         and ids == [s[3] for s in slots] and [s[2] for s in slots] == [k for k, _ in bank]
         and all(r["kind"] == "target" for r, *_ in slots), "Main inputs changed")
    need(held == RESERVE and digest(events) == SNAPSHOT, "Prior ledger changed")
    batch = [e for e in events if e["plan"] == PID]
    reserved = [e["request"] for e in batch if e["kind"] == "reserve"]
    need(len(batch) == 26 and all(e["run"] == RUN for e in batch)
         and batch[0]["kind"] == "claim" and batch[0]["approval"]["slots"] == ids
         and reserved == ids[:CUT] and batch[-1]["kind"] == "reserve"
         and batch[-1]["index"] == CUT-1, "Interrupted plan boundary changed")
    tail = ids[CUT:]
    need(len(tail) == COUNT and digest(tail) == PAYLOADS and set(tail).isdisjoint(reserved)
         and [s[1] for s in slots[12:15]] == list("CBA"), "Wrong boundary or order")
    return slots[CUT:], bank[CUT:], requests[CUT:]


def verified(archive):
    slots, bank, requests = original(archive)
    _, journal, balance = ledger()
    prefix(archive.parent, slots)
    return check_schedule(slots, bank, requests, journal["events"], balance["open_new"]), slots, journal, balance


def inputs(archive):
    return verified(archive)[0]


def report(archive):
    (slots, _, _), all_slots, journal, balance = verified(archive)
    past = Counter(e["request"] for e in journal["events"] if e["kind"] == "reserve")
    overlap = Counter(a for _, a, _, pid in slots if past[pid])
    need(overlap == {"A": 13}, "Unexpected historical overlap")
    sizes = Counter(s[0]["case"] for s in slots if s[1] == "A")
    # The first four complete blocks are absent from the suffix. Count every
    # original prefix for the weight of the single open position.
    weights = Counter(s[0]["case"] for s in all_slots if s[1] == "A")
    counts = Counter(s[1] for s in slots)
    need(counts == dict(A=18, B=18, C=17) and len(weights) == 15, "Panel drift")
    return dict(first=14, last=66, payloads=PAYLOADS, by_arm=counts, cases=len(sizes),
                previously_exposed=overlap, historical_calls=sum(past[s[3]] for s in slots),
                hold=balance["open_new"], missing_weight=1/(len(weights)*weights[slots[0][0]["case"]]),
                prior_settled=12, prior_reserved=13, stress=0, new_calls=0)


if __name__ == "__main__":
    print("AUDIT67 check", dump(report(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz")))
