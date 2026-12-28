"""Recompute phase 102 denominators from the public, redacted records only."""
from collections import Counter
import json
from pathlib import Path


def read(name):
    return json.loads((Path(__file__).resolve().parents[1] / "experiments/results" / (name + ".json")).read_text())


def check(ok):
    if not ok:
        raise ValueError("Published records disagree")


def describe(rows):
    episodes = [e for r in rows for e in r["events"]]
    transitions = [s for r in rows for s in r["selections"]]
    check(all(s["next_graph"] for s in transitions))
    check(all(e["verified"] and bool(e["selects"])==e["carry"] for e in episodes))
    print("traces, requests, graph loads, offers",len(rows),sum(r["requests"] for r in rows),
          len(transitions),len(episodes))
    for label, active, chosen in [("none",False,False),("selection",False,True),
                                  ("active",True,False),("reselect",True,True)]:
        segment = [e for e in episodes if e["active"]==active and bool(e["selects"])==chosen]
        if not segment:
            continue
        print(label,dict(Counter(e["outcome"] for e in segment)),
              "target, overlap, recovered, close at submit",
              sum(bool(e["target"]) for e in segment),sum(bool(e["overlap"]) for e in segment),
              sum(0<e["target"]==e["by_end"] for e in segment),
              sum(e["outcome"]=="submit" and e["closes"] for e in segment))
    for offered in (True,False):
        segment = [s for r in rows for s in r["selections"]
                   if any(e["request"]==s["request"] for e in r["events"])==offered]
        print("selection with new check",offered,dict(Counter(s["outcome"] for s in segment)))


def main():
    history = read("SYMPTOM_HISTORY102")
    rows = history["rows"]
    check(len(rows)==136 and len(history["excluded"])==3)
    describe(rows)
    describe([r for r in rows if not r["short"]])
    carry = read("SYMPTOM_CARRY102")
    expected = [(r["trace"],e["request"]+1) for r in rows for e in r["events"] if e["carry"]]
    check(expected==[(c["trace"],c["request"]) for c in carry["rows"]])
    check(carry["changed"]==len(expected) and sum(c["chars"] for c in carry["rows"])==carry["chars"])
    print("changed, unchanged, chars",len(expected),carry["requests"]-len(expected),carry["chars"])
    receipts = read("SYMPTOM_RECEIPTS102")
    check(receipts["account"]==read("GAP_RECEIPTS101")["account"])
    describe(receipts["rows"])
    panel = read("SYMPTOM_PANEL102")
    prior = read("GAP_PANEL_RESULTS")["rows"]
    check([r["index"] for r in panel["rows"]]==[r["index"] for r in prior if r["status"]=="symptom"])
    check(panel["observed_followups"]==0)
    for r in panel["rows"]:
        p = prior[r["index"]]
        check(all(r[k]==p[k] for k in ("arm","trace","kind")))
        check(r["graph"] and r["carry"]==p["offered"] and r["before"]==(p["offered"] and p["arm"]=="b"))
        check(not r["after"])
    print("reconstructed, carried, explanation before, after",
          len(panel["rows"]),*(sum(r[k] for r in panel["rows"]) for k in ("carry","before","after")))


if __name__=="__main__":
    main()
