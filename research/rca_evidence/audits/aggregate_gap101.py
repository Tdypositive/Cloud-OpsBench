"""Recalculate the key historical, receipt and shadow figures from redacted files."""
from collections import Counter
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / "experiments/results" / (name + ".json")).read_bytes())["rows"]


def audit(rows):
    events=[e for r in rows for e in r["events"]]
    close=[r for r in rows if any(x["closes"] for x in r["useful"])]
    def group(r):
        return r["group"] if "group" in r else (r["family"],r["case"])
    return dict(traces=len(rows),cases=len({group(r) for r in rows}),
                incomplete=sum(not r["base"][1] for r in rows),
                additional=sum(bool(r["useful"]) for r in rows),
                closable=len(close),cases_closable=len({group(r) for r in close}),
                closure_already_proposed=sum(any(x["closes"] and x["shown"] for x in r["useful"]) for r in close),
                closure_on_submit=sum(any(x["closes"] and r["requests"] in x["shown"] for x in r["useful"]) for r in close),
                events=len(events),immediate=sum(e[5]=="match" for e in events),
                at_submit=sum(e[5]=="submit" for e in events))


def main():
    rows=load("GAP_AUDIT101")
    live=load("GAP_RECEIPTS101")
    pairs=load("GAP_PAIRS101")
    if len(rows)!=139 or len(live)!=8 or len(pairs)!=139:
        raise ValueError("Incomplete history")
    exact=[r for r in rows if r["exact"]]
    out=dict(exact=audit(exact), full=audit([r for r in exact if not r["short"]]),sealed=audit(live))
    out["notes"]=dict(traces=sum(bool(r["notes"]) for r in pairs),
                      cases=len({r["group"] for r in pairs if r["notes"]}),
                      goals=Counter(n["goal"] for r in pairs for n in r["notes"]))
    for kind in ("early","order"):
        data=[(r["group"],p) for r in pairs for p in r["probes"] if p["kind"]==kind]
        out[kind]=dict(traces=len(data),cases=len({g for g,p in data}),
                       extra=sum(p.get("vs_offer_extra",0)>0 for g,p in data),
                       displaced=sum(p.get("vs_offer_lost",0)>0 for g,p in data),
                       compared=sum("vs_offer_lost" in p for g,p in data))
    return out


if __name__=="__main__":
    print(json.dumps(main(),sort_keys=True,indent=2))
