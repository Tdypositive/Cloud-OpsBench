"""Reproduce phase 101.4 active and silent results with case-level sensitivity."""
from pathlib import Path
import json
from aggregate_panel100 import aggregate


def analyze(rows):
    totals=aggregate(rows)
    totals["rationale"]=totals.pop("summary")
    data={(r["trace"],r["rep"],r["arm"]):r for r in rows if r["kind"]!="no_update"}
    traces=sorted({i for i,j,arm in data})
    if len(traces)!=8 or len(data)!=32 or totals["silent"]["cases"]!=2:
        raise ValueError("Wrong panel")
    def outcome(row):
        return int(bool(row.get("added")))
    deltas={}
    for i in traces:
        deltas[str(i)]=[outcome(data[i,j,"b"])-outcome(data[i,j,"a"]) for j in (1,2)]
    rounds=[sum(d[j] for d in deltas.values()) for j in (0,1)]
    omission=[(sum(rounds)-sum(d))/14 for d in deltas.values()]
    positive=sum(sum(v)>0 for v in deltas.values())
    complete=all(r["status"] not in ("missing","invalid") for r in rows)
    totals["primary"]=dict(delta=sum(rounds)/16, per_case=deltas, by_round=rounds,
        leave_one_out=[min(omission),max(omission)], positive_cases=positive,
        negative_cases=sum(sum(v)<0 for v in deltas.values()), complete=complete,
        signal=sum(rounds)>=2 and min(rounds)>=0 and positive>=2)
    return totals


if __name__=="__main__":
    data=json.loads((Path(__file__).resolve().parents[1]/"experiments/results/GAP_PANEL_RESULTS.json").read_bytes())
    stats=analyze(data["rows"])
    if "stats" in data and data["stats"]!=stats:
        raise ValueError("Summary changed")
    print(json.dumps(stats,sort_keys=True,indent=2))
