"""Rebuild paired estimates from the redacted eight-row report, no network or model."""
import json
from math import comb
from pathlib import Path
from statistics import mean

A, B = "native_baseline", "native_cdea"


def paired(deltas):
    wins, losses = deltas.count(1), deltas.count(-1)
    m = wins+losses
    p = min(1, 2*sum(comb(m,i) for i in range(min(wins,losses)+1))/(2**m)) if m else 1
    omitted = [mean(deltas[:i]+deltas[i+1:]) for i in range(len(deltas))] if len(deltas)>1 else []
    return dict(n=len(deltas), gain=wins, loss=losses, difference=mean(deltas) if deltas else None,
                exact_p=p if deltas else None, leave_one_out=[min(omitted),max(omitted)] if omitted else [])


def calculate(report):
    rows = report["rows"]
    cells = {(r["case"],r["arm"]): r for r in rows}
    cases = sorted({r["case"] for r in rows})
    if len(cases)!=4 or len(rows)!=8 or set(cells)!={(c,a) for c in cases for a in (A,B)}:
        raise ValueError("Retain all four pairs")
    def correct(c,a):
        r = cells[c,a]
        return int(r["status"]=="accept" and r["metrics"]["JRA"]==1)
    def diff(c):
        return correct(c,B)-correct(c,A)
    both = [c for c in cases if all(cells[c,a]["status"]=="accept" for a in (A,B))]
    result = dict(planned=paired(list(map(diff,cases))), submitted=paired(list(map(diff,both))),
                  groups={}, cases={c:diff(c) for c in cases},
                  family={f:paired([diff(c) for c in cases if c.split("/")[1]==f])
                          for f in sorted({c.split("/")[1] for c in cases})})
    for arm, label in ((A,"A"),(B,"B")):
        complete = [r for r in rows if r["arm"]==arm and "metrics" in r]
        events = [e for r in complete for e in r.get("evidence",[])]
        result["groups"][label] = dict(
            correct=sum(correct(c,arm) for c in cases), finished=len(complete),
            submitted=sum(r["status"]=="accept" for r in complete),
            verified=sum("evidence" in r for r in complete),
            with_summary=sum(any(e["delivered"] for e in r.get("evidence",[])) for r in complete),
            **{k:sum(e.get(k,0) for e in events) for k in
               ("offered","matched","repeated","added","delivered","chars")},
            visible=sum(e.get("visible_next") is True for e in events),
            with_next=sum(e.get("visible_next") is not None for e in events),
            **{k:round(sum(r[k] for r in complete),2) for k in
               ("steps","tools","calls","tokens","prompt","output","reasoning","debit","seconds")})
    return result


if __name__ == "__main__":
    source = Path(__file__).resolve().parents[1]/"experiments/results/STATE_ONLINE_RESULTS.json"
    report = json.loads(source.read_bytes())
    result = calculate(report)
    if "analysis" in report and report["analysis"]!=result:
        raise ValueError("Inconsistent derived measures")
    print(json.dumps(result,indent=2,sort_keys=True))
