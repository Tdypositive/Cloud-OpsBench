"""Frozen historical tool transcripts + append-only offline counterfactuals. No SDK calls."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from statistics import mean
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS

from controller87 import (stage,engine,REPO,need,digest,dump,read,BASE,FIRST,capture,proc,
                          metadata_canary,tool_steps,signature)
from cdea_quiet_placement import PlacementLedger
from cdea_gap_guidance import identity
from cdea_actions import validated_arguments
from evidence88 import annotate,plan,feedback
from object_trajectory import snapshot
from observation_helpers import resource_type

MODES=("current","discovery","broad","focused","direct")
DEPTH=6  # Observation window for comparing policies, never an action feature.


def view(ledger):
    return sorted(snapshot([(c,i) for c,i in ledger.evaluated if i.get("candidate_source")=="observed"]),
                  key=lambda h:(h["fault_object"],h["root_cause"]))


def simulate(ledger,registry,mode):
    from runtime.core import ToolExecutor
    executor=ToolExecutor(registry)
    saved=view(ledger)
    extra,events=[],[]
    def key(tool,args):
        valid=validated_arguments(tool,args,registry,ledger.namespace)
        return identity(tool,valid) if valid is not None else None
    seen={key(e["tool"],e["args"]) for e in ledger.entries}
    stop="window"
    for _ in range(DEPTH):
        goal,w=plan(ledger,registry,mode)
        if not w:
            stop=goal
            break
        tool,args=w["tool"],w["arguments"]
        action=key(tool,args)
        need(action is not None and action not in seen,"Invalid or repeated action")
        need(w["basis"] in {e["step"] for e in ledger.entries if e["status"]=="observed" and not e["error"]},
             "No observed source")
        seen.add(action)
        before=view(ledger)
        result=executor.execute(tool,args)
        ref=max((e["step"] for e in ledger.entries),default=0)+1
        step=dict(action_type="tool",step_id=ref,action_name=tool,action_input=args,
                  observation=result["observation"],error=result["error"])
        ledger.append(NS(**step))
        extra.append(step)
        status=ledger.entries[-1]["status"]
        after=view(ledger)
        events.append(dict(goal=goal,ref=ref,basis=w["basis"],action=tool+"/"+(resource_type(args) or "-"),
                           status=status,changed=after!=before,pool=after))
        if status!="observed":
            stop="unobserved"
            break
    return dict(before=saved,events=events,stop=stop,extra=extra,notes=annotate(ledger),packet=feedback(ledger))


def experiment(rec,rt,rules):
    from tools.cloudops import create_k8s_tools,build_tool_registry
    p,c=rec[:2]
    ns=read(p)["metadata"]["namespace"]
    location=REPO/"benchmark/boutique"/c[0]/c[1]
    original=tool_steps(rec)
    out={}
    with metadata_canary(location) as guard:
        registry=build_tool_registry(create_k8s_tools(str(location),system="boutique",fault_category=c[0]))
        for mode in MODES:
            ledger=PlacementLedger(ns,rt.component,rules)
            for s in original:
                ledger.append(NS(**s))
            if not out:
                notes=annotate(ledger)
            out[mode]=simulate(ledger,registry,mode)
            need(out[mode]["before"]==out["current"]["before"],"Starting candidate set changed")
            need([signature(vars(s)) for s in ledger.steps[:len(original)]]==[signature(s) for s in original],
                 "Historical prefix changed")
        need(not guard["label_read_attempts"],"Premature label access")
    return notes,out


def facts(pool,grade):
    matched=[h for h in pool if grade(h)["JRA"]]
    def supported(h,depth):
        return h["flags"][:depth]==["supported"]*depth
    return dict(joint=bool(matched),obj=any(grade(h)["CA"] for h in pool),
                bm=any(supported(h,2) for h in matched),bml=any(supported(h,3) for h in matched),
                strict=any(supported(h,4) for h in matched),
                rival=any(supported(h,2) and not grade(h)["JRA"] for h in pool))


def metrics(ann,steps):
    raw=proc(ann,steps)
    return dict(raw,reads=len(steps))


def outcome(x,original,ann,grade,native):
    before=facts(x["before"],grade)
    events=[dict({k:v for k,v in e.items() if k!="pool"},**facts(e["pool"],grade)) for e in x["events"]]
    after=facts(x["events"][-1]["pool"],grade) if events else before
    for k,event in enumerate(events,1):
        event["score"]=metrics(ann,original+x["extra"][:k])
    score=events[-1]["score"] if events else native
    need(set(native["hits"])<=set(score["hits"]),"Previously established evidence lost")
    choices=x["packet"]["alternatives"]
    feedback_score=dict(count=len(choices),hit=any(grade(h)["JRA"] for h in choices),
                        rival=any(not grade(h)["JRA"] for h in choices),
                        sources=[dict(correct=bool(grade(h)["JRA"]),refs=h["refs"]) for h in choices])
    return dict(before=before,events=events,after=after,stop=x["stop"],score=score,feedback=feedback_score,
                notes=[(n["ref"],n["code"]) for n in x["notes"]])


def summarize(group,mode):
    total=Counter(n=len(group),cases=len({r["case"] for r in group}))
    for r in group:
        b=r["arms"][mode]
        x,y=r["native"],b["score"]
        f=b["feedback"]
        total.update(pre_bm=int(b["before"]["bm"]),pre_joint=int(b["before"]["joint"]),
                     shown=int(f["count"]>0),shown_hit=int(f["hit"]),
                     shown_mixed=int(f["hit"] and f["rival"]),
                     shown_wrong_only=int(f["rival"] and not f["hit"]))
        total.update(active=int(bool(b["events"])),extra=len(b["events"]),
                     changed=sum(e["changed"] for e in b["events"]),
                     nonobserved=sum(e["status"]!="observed" for e in b["events"]),
                     limit=int(b["stop"]=="window"),lost=len(set(x["hits"])-set(y["hits"])),
                     complete=int(y["ecr"]),closure_lost=int(x["ecr"] and not y["ecr"]),
                     ee_down=int(y["ee"]<x["ee"]),mc_up=int(y["mc"]>x["mc"]))
        for field,v in b["after"].items():
            total[field]+=int(v)
            total["new_"+field]+=int(v and not b["before"][field])
            total["lost_"+field]+=int(not v and b["before"][field])
    for k in ("mc","ee","ecr"):
        total["native_"+k]=round(mean(r["native"][k] for r in group),6)
        total[k]=round(mean(r["arms"][mode]["score"][k] for r in group),6)
    return total


def paired87(frozen,active):
    """Correct the fixed-window interpretation. Keep every original action, even later duplicates."""
    comparisons=defaultdict(list)
    for (b,v,c),r in zip(frozen,active,strict=True):
        if not c or not r["correct"]:
            continue
        steps,plans,calls=c
        common=all(plans.get(a,{}).get("walk") for a in ("pods","quiet","log"))
        for arm,p in plans.items():
            if not p["walk"]:
                continue
            k=p["at"]
            extra=[calls[t["receipt"]] for t in p["walk"]]
            future={t["receipt"] for t in v["history"][k:]}
            later=sum(t["receipt"] in future for t in p["walk"])
            ann=r["_ann"]
            new=metrics(ann,steps[:k]+extra+steps[k:])
            old=r["native"]
            row=dict(id=r["id"],extra=len(extra),later=later,old=old,new=new)
            comparisons["all_"+arm].append(row)
            if common:
                comparisons["common_"+arm].append(row)
    out={}
    for key,pairs in comparisons.items():
        out[key]=dict(n=len(pairs),extra=sum(t["extra"] for t in pairs),later=sum(t["later"] for t in pairs),
            lost=sum(bool(set(t["old"]["hits"])-set(t["new"]["hits"])) for t in pairs),
            lost_ecr=sum(t["old"]["ecr"]>t["new"]["ecr"] for t in pairs),
            ee_down=sum(t["old"]["ee"]>t["new"]["ee"] for t in pairs),
            scores={side:{m:round(mean(t[side][m] for t in pairs),6) for m in ("mc","ee","ecr")}
                    for side in ("old","new")})
    return out


def pair(a,b):
    """Tool positions only. Internal step IDs differ across historical runs."""
    left,right=([signature(s)[1:] for s in steps] for steps in (a,b))
    prefix=0
    for x,y in zip(left,right):
        if x!=y:
            break
        prefix+=1
    return dict(common=prefix,equal=left==right,shared=[[i,j] for i,x in enumerate(left,1)
                                                        for j,y in enumerate(right,1) if x==y])


def evaluate(records,frozen,runs):
    from evaluation import load_ground_truth,load_process_annotation,prediction_scores
    rows=[]
    cases={}
    for index,(rec,(b,v,_),(notes,arms)) in enumerate(zip(records,frozen,runs,strict=True),1):
        case=b["case"]
        root=REPO/"process-label/boutique"/case[0]
        label=load_ground_truth(root,case[1])
        ann=load_process_annotation(root,case[1])
        def grade(h):
            return prediction_scores([h],label)
        original=tool_steps(rec)
        native=metrics(ann,original)
        offsets={s["step_id"]:i for i,s in enumerate(original,1)}
        rank=next((j for j,h in enumerate(b["draft"],1) if grade(h)["JRA"]),None)
        pool=[facts(t["pool"],grade) for t in b["timeline"]]
        first={k:next((j for j,z in enumerate(pool,1) if z[k]),None) for k in ("joint","obj","bm")}
        responses={a:outcome(x,original,ann,grade,native) for a,x in arms.items()}
        category=label["fault_taxonomy"]
        detail=dict(id=index,case=cases.setdefault(case,len(cases)+1),binding=b["binding"],
                    correct=rank==1,object_ok=bool(grade(b["draft"][0])["CA"]),
                    draft_rank=rank,first=first,category=category,native=native,
                    tools=[t["tool"]+"/"+(t["resource"] or "-") for t in b["timeline"]],
                    historical_refs=list(offsets),
                    original_notes=[(n["ref"],n["code"]) for n in notes],
                    arms=responses,_ann=ann)
        rows.append(detail)
    additive=paired87(frozen,rows)
    for r in rows:
        del r["_ann"]
    wrong=[r for r in rows if not r["correct"]]
    need(len(wrong)==26 and len(rows)==139 and len(cases)==96,"Development set changed")
    groups=dict(all=rows,correct=[r for r in rows if r["correct"]],wrong=wrong)
    for r in wrong:
        groups.setdefault("miss_"+r["category"],[]).append(r)
    aggregate={name:{m:summarize(group,m) for m in MODES} for name,group in groups.items()}
    histories=[tool_steps(rec) for rec in records]
    pairs=[dict(case=x["case"],miss=x["id"],hit=y["id"],
                **pair(histories[x["id"]-1],histories[y["id"]-1]))
           for x in wrong for y in groups["correct"] if x["case"]==y["case"]]
    return dict(summary=aggregate,additive87=additive,pairs=pairs,rows=rows)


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
            runs=[experiment(rec,rt,rules) for rec in records]
            # Commit only reproducible state. Python set iteration may change ordering of equivalent identities.
            for _,arms in runs:
                for x in arms.values():
                    x["packet"]["alternatives"].sort(key=dump)
            lock=digest(dump(runs))
            return dict(base=BASE,phase72=FIRST,freeze=lock,model_calls=0,**evaluate(records,frozen,runs))


if __name__=="__main__":
    report=main()
    items=report.pop("rows")
    print(json.dumps(report,sort_keys=True,indent=2)[:-1].rstrip()+',\n  "rows": [')
    print(",\n".join("    "+json.dumps(r,sort_keys=True,separators=(",",":")) for r in items))
    print("  ]\n}")
