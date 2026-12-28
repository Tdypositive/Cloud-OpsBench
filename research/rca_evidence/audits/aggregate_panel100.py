"""Recompute paired counts from the redacted release; no provider, archive or evaluator."""
from collections import Counter
from pathlib import Path
import json


def aggregate(rows):
    if len(rows)!=40 or [r["index"] for r in rows]!=list(range(40)):
        raise ValueError("Incomplete planned denominator")
    out={}
    for key in ("summary","silent","all"):
        part=[r for r in rows if key=="all" or (r["kind"]=="no_update")== (key=="silent")]
        indexed={(r["trace"],r["rep"],r["arm"]):r for r in part}
        cases=sorted({r["trace"] for r in part})
        if len(indexed)!=len(part) or len(part)!=4*len(cases):
            raise ValueError("Incomplete crossover")
        result={"cases":len(cases)}
        for arm in "ab":
            group=[r for r in part if r["arm"]==arm]
            stats=Counter(r["status"] for r in group)
            stats["planned"]=len(group)
            for name in ("prompt","output","tokens","reasoning","charged","repeated","matches","new_joint","added","offered"):
                stats[name]=sum(r.get(name,0) for r in group)
            stats["with_milestone"]=sum(bool(r.get("added")) for r in group)
            result[arm]=dict(stats)
        transitions=Counter()
        contrasts={}
        for name, pairs in (
            ("across",[(indexed[i,j,"a"],indexed[i,j,"b"]) for i in cases for j in [1,2]]),
            ("within",[(indexed[i,1,k],indexed[i,2,k]) for i in cases for k in "ab"])):
            valid=[(u,v) for u,v in pairs if "decision" in u and "decision" in v]
            contrasts[name]=dict(planned=len(pairs),valid=len(valid),
                                 changed=sum(u["decision"]!=v["decision"] for u,v in valid))
            if name=="across":
                transitions.update(u["status"]+"->"+v["status"] for u,v in pairs)
        result.update(transitions=dict(transitions),decisions=contrasts)
        out[key]=result
    return out


if __name__=="__main__":
    doc=json.loads((Path(__file__).resolve().parents[1]/"experiments/results/STATE_PANEL_RESULTS.json").read_bytes())
    result=aggregate(doc["rows"])
    if result!=doc["stats"]:
        raise ValueError("Aggregate mismatch")
    print(json.dumps(result,sort_keys=True,indent=2))
