"""Reproduce the phase 103 summary using only public redacted rows and the standard library."""
from collections import Counter
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((ROOT / "experiments/results" / (name + ".json")).read_text())


def check(condition):
    if not condition:
        raise ValueError("Mismatched shadow history")


def summary(rows):
    return dict(traces=len(rows), cases=len({r["group"] for r in rows}),
                wrong=sum(not r["correct"] for r in rows),
                first_gain=sum(bool(r["path"][0]["added"]) for r in rows),
                first_closed=sum(r["path"][0]["closes"] for r in rows),
                last_closed=sum(r["path"][-1]["closes"] for r in rows),
                first_joint=sum(not r["joint_before"] and r["path"][0]["joint"] for r in rows),
                last_joint=sum(not r["joint_before"] and r["path"][-1]["joint"] for r in rows),
                reads=sum(len(r["path"]) for r in rows))


def main():
    report = read("EVIDENCE_REUSE103")
    rows = report["rows"]
    submitted = [(r, e) for r in read("SYMPTOM_HISTORY102")["rows"]
                 for e in r["events"] if e["outcome"] == "submit"]
    old = read("MISSED_EVIDENCE")["rows"]
    check(len(rows) == len(submitted) == 20 and report["requests"] == 909 and report["exact"] == 136)
    for row, (r, event) in zip(rows, submitted, strict=True):
        before = old[row["trace"]-1]
        check(row["trace"] == r["trace"] == before["trace"] and row["group"] == r["group"])
        check(row["request"] == r["requests"] and row["carry"] == event["carry"])
        check(row["joint_before"] == before["baseline_bm"] and row["correct"] == before["correct"])
        check((row["path"][-1]["joint"] and not row["joint_before"]) == before["add_bm"])
        for step, earlier in zip(row["path"], before["route"], strict=True):
            check((step["action"], step["goals"], step["added"], step["closes"]) ==
                  (earlier["action"], earlier["goals"], earlier["gain"], earlier["finish"]))
        check(bool(row["projection"]) == (event["goals"] == ["service_impact"]))
        if row["projection"]:
            refs = row["projection"]["refs"]
            check(all(0 < i < row["request"] for i in refs))
            check(bool(refs) == (row["projection"]["status"] != "open"))
    for name, group in [("all", rows), ("zero first gain", [r for r in rows if not r["path"][0]["added"]]),
                        ("wrong", [r for r in rows if not r["correct"]])]:
        print(name, summary(group))
    print("backend status, first gain", Counter((r["projection"]["status"],r["path"][0]["added"])
                                                for r in rows if r["projection"]))


    deletion = ROOT / "experiments/results/DEPENDENCY103.json"
    if deletion.exists():
        comparisons = Counter()
        for r, d in zip(rows, read("DEPENDENCY103")["rows"], strict=True):
            check((r["trace"], r["group"]) == (d["trace"], d["group"]))
            check(len(d["candidates"]) == len(r["path"])+1)
            if len(r["path"]) < 2:
                check(d["second_prior"] is None and d["second_after"] is None)
                check(d["joint_without_first"] == r["joint_before"])
                continue
            new = not r["joint_before"] and r["path"][-1]["joint"]
            first = next((i for i,s in enumerate(r["path"],1) if new and s["joint"]), None)
            comparisons[first, d["second_prior"], d["second_after"], d["joint_without_first"]] += 1
        print("first new joint step, second available before/after, joint after deletion", comparisons)


if __name__ == "__main__":
    main()
