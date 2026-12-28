"""Phase 66 offline main-panel builder and settlement verification. No sender."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters import REPO, engine
from blind_node_review import digest as text_id, dump
from blind_three_arm import manifest, payload, prompts
from blind_three_history import verify_plan
from blind_three_replay import freeze
from branch_ledger import SELECT, RESERVE, digest, fold, need, paths
from overnight_budget import billed_tokens, MODEL

COUNT = 66
ORDER = "a9b242e66966716d846ad3a4b655971c416f829bc07e251a84c34aef9d5ad394"
PAYLOADS = "88ed0772da5b61f0f54ecf6e3ed0adab4273704b8468f71222283f52dc1f0fc3"


def main_only(slots):
    chosen = slots[:COUNT]
    need(len(chosen) == COUNT and all(r["kind"] == "target" for r, *_ in chosen)
         and all(r["kind"] != "target" for r, *_ in slots[COUNT:]), "Main boundary")
    need(len({r["case"] for r, *_ in chosen}) == 15
         and len({r["prefix"] for r, *_ in chosen}) == 22
         and all(r["lead"] is not None for r, *_ in chosen), "Unbound main cohort")
    for i in range(0, COUNT, 3):
        block = chosen[i:i+3]
        need(len({r["uid"] for r, *_ in block}) == 1 and {a for _, a, *_ in block} == set("ABC"),
             "Incomplete three-arm block")
    bank, requests = [], []
    for r, arm, key, pid in chosen:
        text = prompts(r["body"], r["focus"])[arm]
        req = payload(text)
        need(text_id(text) == key and digest(req) == pid and req["model"] == MODEL,
             "Frozen call drift")
        bank.append((key, text))
        requests.append(req)
    need(text_id(dump([k for k, _ in bank])) == ORDER
         and digest([digest(p) for p in requests]) == PAYLOADS, "Not the phase 65 main order")
    return chosen, bank, requests


def inputs(archive):
    from reconcile_blind import extract
    from blind_review_batch import verified
    with TemporaryDirectory() as tmp:
        extract(archive, Path(tmp))
        samples = json.loads((Path(tmp)/"views.json").read_bytes())
        verified(samples)
    with TemporaryDirectory() as tmp, engine(REPO) as rt, redirect_stdout(StringIO()):
        _, slots, plan = freeze(Path(tmp), rt, samples)
    verify_plan(plan)
    main, bank, requests = main_only(slots)
    need(manifest(main)["main"] == plan["main"], "Main manifest drift")
    return main, bank, requests


def ledger():
    home = Path(paths(SELECT))
    act, opening, journal = [json.loads((home/(n+".json")).read_bytes())
                             for n in ("activation", "opening", "journal")]
    balance = fold(journal, opening, SELECT, act["opening_sha256"])
    need(act["branch"] == SELECT and act["mode"] == "active", "Wrong ledger")
    return act, journal, balance


def reconcile(slots, approval, events, run, raw):
    """Only the verified serial prefix can be used. Retain every planned denominator."""
    need(len(slots) == approval["calls"] and approval["reserve"] == RESERVE
         and [pid for _, _, _, pid in slots] == approval["slots"], "Schedule mismatch")
    stream = [e for e in events if e["plan"] == approval["plan"]]
    need(stream and stream[0]["kind"] == "claim" and stream[0]["approval"] == approval
         and all(e["run"] == run for e in stream), "Claim or run mismatch")
    stream = stream[1:]
    settled, held = divmod(len(stream), 2)
    need(len(raw) <= settled and settled+held <= len(slots), "Unbound responses")
    peak = debit = 0
    totals = defaultdict(Counter)
    replies, seen = [], set()
    for i in range(settled + held):
        row, arm, key, pid = slots[i]
        reserve = stream[2*i]
        need(reserve["kind"] == "reserve" and reserve["index"] == i
             and reserve["request"] == reserve["slot"] == pid, "Reservation drift")
        peak = max(peak, debit + RESERVE)
        need(peak <= approval["batch_cap"], "Reservation above limit")
        if i == settled:
            break
        receipt = stream[2*i+1]
        need(receipt["kind"] == "settle" and receipt["index"] == i and receipt["request"] == pid
             and 0 < receipt["debit"] <= RESERVE, "Settlement drift")
        debit += receipt["debit"]
        if i >= len(raw):
            continue
        item = raw[i]
        usage, rid = item["usage"], item["id"]
        need(item["model"] == MODEL and rid and rid not in seen
             and digest([MODEL, rid]) == receipt["receipt"]
             and billed_tokens(usage) == receipt["debit"], "Unmatched receipt")
        seen.add(rid)
        choices = item.get("choices") or []
        choice = choices[0] if len(choices) == 1 else {}
        stop = choice.get("finish_reason") == "stop"
        content = (choice.get("message") or {}).get("content") if stop else None
        replies.append(dict(prompt_sha256=key, payload_sha256=pid, text=content))
        totals[arm].update(dict(n=1, stopped=int(stop), input=usage["prompt_tokens"],
                                output=usage["completion_tokens"], provider=usage["total_tokens"],
                                ledger=receipt["debit"]))
    return replies, dict(planned=len(slots), reserved=settled+held, settled=settled, saved=len(raw),
                         unreserved=len(slots)-settled-held, held=held*RESERVE, peak=peak,
                         debit=debit, cap=approval["batch_cap"], by_arm=totals)


def check():
    _, _, balance = ledger()
    slots, _, reqs = inputs(Path(os.environ["RUNNER_TEMP"])/"saved.tar.gz")
    print("AUDIT66 offline", dump(dict(count=len(reqs), cases=len({s[0]["case"] for s in slots}),
          bytes=sum(len(p["messages"][0]["content"].encode()) for p in reqs), order=ORDER,
          payloads=PAYLOADS, reserve=RESERVE, held=balance["open_new"], sent=0)))


if __name__ == "__main__":
    check()
