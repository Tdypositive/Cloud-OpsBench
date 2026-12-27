"""No replay dependencies. Validate redacted rows, split by case and recompute errors."""
from collections import Counter
import json
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
RULES = {
    "detail": lambda r:r["detail"],
    "relations": lambda r:bool(r["relation"]),
    "controller": lambda r:r["relation"] in ("owner","deficit"),
    "focused": lambda r:r["relation"]=="deficit" or r["shared"],
    "shared": lambda r:r["shared"],
}


def read(name):
    return json.loads((BASE/(name+".json")).read_text())["rows"]


def require(ok):
    if not ok:
        raise ValueError("Inconsistent evidence panel")


def load():
    rows = read("FORECAST103")
    history = [(r,e) for r in read("SYMPTOM_HISTORY102") for e in r["events"]]
    panel = {r["group"] for r,e in history if e["outcome"]=="submit"}
    require(len(rows)==88 and len(panel)==11)
    for row,(r,e) in zip(rows,history,strict=True):
        require((row["trace"],row["request"],row["first"],row["first_gain"],row["goal"])==
                (r["trace"],e["request"],e["proposed"],e["target"],e["goals"]))
        require(row["group"]==r["group"] and row["known_group"]==(r["group"] in panel)
                and row["terminal"]==(e["outcome"]=="submit") and row["short"]==r["short"])
        flags=row["joint"]
        require(2<=len(flags)<=4 and row["usable_second"]==(len(flags)>=3))
        unlock = len(flags)>=3 and row["available"] and not row["prior"]
        require(row["unlocked"]==unlock and row["dependent"]==
                (unlock and not any(flags[:2]) and flags[2] and not row["without_first"]))
        require((not row["shared"] or row["relation"]=="owner")
                and bool(row["relation"])==bool(row["next_kind"]))
    return rows


def matrix(rows, rule, target):
    cells=Counter((bool(rule(r)),r[target]) for r in rows)
    return tuple(cells[key] for key in [(True,True),(True,False),(False,True),(False,False)])


def report(rows):
    print("n / groups / failed",len(rows),len({r["group"] for r in rows}),sum(r["failed"] for r in rows))
    for metric in ["unlocked","dependent"]:
        print(metric,"positive cases",len({r["group"] for r in rows if r[metric]}))
        for key,rule in RULES.items():
            print(key,*matrix(rows,rule,metric))
    hits=[r for r in rows if r["unlocked"] and r["relation"]]
    print("next kind matched",sum(r["second"].split("/")[1:2]==[r["next_kind"]] for r in hits),len(hits))
    print("joint first at 3",sum(len(r["joint"])==4 and not any(r["joint"][:3])
                                  and r["joint"][3] for r in rows))


if __name__=="__main__":
    rows=load()
    print("columns: TP FP FN TN")
    for group, subset in [("all",rows),("terminal",[r for r in rows if r["terminal"]]),
                          ("known",[r for r in rows if r["known_group"]]),
                          ("other",[r for r in rows if not r["known_group"]]),
                          ("full",[r for r in rows if not r["short"]])]:
        print(group)
        report(subset)
