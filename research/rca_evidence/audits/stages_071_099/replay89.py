"""Phase 89. Reuse the phase 88 executor. Score only after freezing all arms."""
from collections import Counter
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import replay88 as baseline
from controller87 import stage, engine, REPO, need, digest, dump, BASE, FIRST, capture, tool_steps
from contrast89 import verification, MODES, plan, packet, TAINT, CORDON, SELECTOR

HERE=Path(__file__).resolve().parents[2]
LOCK88="e297d0883d0474cad308546f0483aeca49cf763ecbae6370475a4fdba6c8528b"
WINDOW=12  # observation guard only, never supplied to policy
original_simulate=baseline.simulate


def simulate(ledger,registry,mode):
    result=original_simulate(ledger,registry,mode)
    result["packet"]["alternatives"].sort(key=dump)
    result["context"]=sorted(packet(ledger,registry),key=dump)
    result["review"]=verification(ledger,result["packet"]["alternatives"])
    valid={e["step"] for e in ledger.entries if e["status"]=="observed" and not e.get("error")}
    for item in result["context"]:
        need(item["refs"] and set(item["refs"])<=valid,"Context has an unobserved source")
    return result


def inspect_context(context,grade,draft):
    # Draft is joined exclusively for error analysis. No automatic rejection or reranking.
    result=[]
    for x in context:
        row={k:v for k,v in x.items() if k not in {"fault_object","root_cause","limit"}}
        if "root_cause" in x:
            row.update(matches=bool(grade(x)["JRA"]),mechanism=x["root_cause"])
        if x["kind"]=="placement":
            same=draft["fault_object"]==x["fault_object"]
            reason=draft["root_cause"]
            row.update(draft_role="different_object" if not same else
                       "no_ordinary_taint_witness" if reason==TAINT and not x["ordinary_taint_seen"] else
                       "selector" if reason==SELECTOR else "cordon" if reason==CORDON else "other")
        result.append(row)
    return result


def summarize(rows,mode):
    result=baseline.summarize(rows,mode)
    for r in rows:
        a=r["arms"][mode]
        ctx=a["context"]
        b=r["arms"]["direct"]
        leads=[p for p in ctx if "matches" in p]
        review=a["review"]
        result.update(held=int(review["candidates"]<a["feedback"]["count"]),
                      held_hit=int(a["feedback"]["hit"] and not review["matches"]),
                      kept_wrong_only=int(review["unmatched_only"]),
                      peer_partial=int(any(i.get("peer_nodes") and not i["coverage_complete"] for i in review["issues"])),
                      peer_full=int(any(i.get("coverage_complete") for i in review["issues"])),
                      ee_up=int(a["score"]["ee"]>r["native"]["ee"]),
                      lost_vs_direct=sum(k not in a["score"]["hits"] for k in b["score"]["hits"]),
                      bm_lost_vs_direct=int(b["after"]["bm"] and not a["after"]["bm"]),
                      bm_gain_vs_direct=int(not b["after"]["bm"] and a["after"]["bm"]),
                      only_unmatched_leads=int(bool(leads) and not any(x["matches"] for x in leads)),
                      mixed_leads=int(any(x["matches"] for x in leads) and any(not x["matches"] for x in leads)),
                      lead_hit=int(any(x["matches"] for x in leads)),
                      both_supported=int(a["after"]["bm"] and a["after"]["rival"]),
                      no_bm_with_lead=int(not a["after"]["bm"] and any(x["matches"] for x in leads)))
        result.update(set("trace_"+p["kind"] for p in ctx))
        result.update(set("direction_"+p["direction"] for p in ctx if "direction" in p))
        result.update(set("role_"+p["draft_role"] for p in ctx if "draft_role" in p))
        result.update("read_"+e["goal"] for e in a["events"])
    return dict(result)


def score(records,frozen,runs):
    from evaluation import load_ground_truth,load_process_annotation,prediction_scores
    saved=(HERE/"experiments/results/EVIDENCE_REPLAY.json").read_bytes()
    need(digest(saved.decode())==LOCK88,"Reference changed")
    ref=json.loads(saved)
    rows=[]
    for rec,(b,_,_),(_,arms),old in zip(records,frozen,runs,ref["rows"],strict=True):
        case=b["case"]
        root=REPO/"process-label/boutique"/case[0]
        label=load_ground_truth(root,case[1])
        ann=load_process_annotation(root,case[1])
        def grade(h):
            return prediction_scores([h],label)
        orig=tool_steps(rec)
        native=baseline.metrics(ann,orig)
        draft=b["draft"][0]
        correct=bool(grade(draft)["JRA"])
        need(correct==old["correct"] and dump(native)==dump(old["native"]),"Original changed")
        outcomes={}
        for mode,x in arms.items():
            o=baseline.outcome(x,orig,ann,grade,native)
            if mode in ("current","direct"):
                need(dump(o)==dump(old["arms"][mode]),"Control changed")
            o["context"]=inspect_context(x["context"],grade,draft)
            guarded=x["review"]["alternatives"]
            good=any(grade(h)["JRA"] for h in guarded)
            o["review"]=dict(issues=x["review"]["issues"],candidates=len(guarded),matches=good,
                             unmatched_only=bool(guarded and not good))
            outcomes[mode]=o
        row={k:old[k] for k in ("case","id","category","binding","historical_refs")}
        rows.append(dict(row,correct=correct,native=native,arms=outcomes))
    need(len(rows)==139 and sum(r["correct"] for r in rows)==113,"Population changed")
    groups=dict(all=rows,correct=[r for r in rows if r["correct"]],wrong=[r for r in rows if not r["correct"]])
    for r in groups["wrong"]:
        groups.setdefault("miss_"+r["category"],[]).append(r)
    summary={k:{m:summarize(g,m) for m in MODES} for k,g in groups.items()}
    # Intern identical arms per row only after scoring.
    for r in rows:
        arms=r["arms"]
        for i,m in enumerate(MODES):
            earlier=next((n for n in MODES[:i] if arms[n]==arms[m]),None)
            if earlier:
                arms[m]={"same_as":earlier}
    return dict(summary=summary,rows=rows)


def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    with TemporaryDirectory() as d,redirect_stdout(StringIO()):
        _,records=stage(Path(d))
        with engine(REPO) as rt:
            rules=rt.component.load_rules()
            frozen=[capture(rec,rt,rules) for rec in records]
            need(digest(dump([r[0] for r in frozen]))==BASE and digest(dump([r[1] for r in frozen]))==FIRST,
                 "Historical binding changed")
            with patch.object(baseline,"plan",plan),patch.object(baseline,"simulate",simulate), \
                 patch.object(baseline,"DEPTH",WINDOW),patch.object(baseline,"MODES",MODES):
                runs=[baseline.experiment(rec,rt,rules) for rec in records]
            lock=digest(dump(runs))
            return dict(base=BASE,phase72=FIRST,phase88=LOCK88,freeze=lock,model_calls=0,
                        **score(records,frozen,runs))


if __name__=="__main__":
    result=main()
    items=result.pop("rows")
    print(json.dumps(result,sort_keys=True,indent=2)[:-1].rstrip()+',\n  "rows": [')
    print(",\n".join("    "+json.dumps(r,sort_keys=True,separators=(",",":")) for r in items))
    print("  ]\n}")
