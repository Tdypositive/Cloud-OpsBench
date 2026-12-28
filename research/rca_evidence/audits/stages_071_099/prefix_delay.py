"""Follow every equal-length loss, inspect competitors, delay by one archived read."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from prefix_creation import (stage, replay, variants, branch, read, engine, REPO, digest, dump, need,
                             bm, compare, BASE)

FIRST = "2f031fab844f2c6ffde293a192acb72b08a79d00fdeb2f3ab59d520879dac7d2"


def delay(rec, original, rt, rules):
    from tools.cloudops import create_k8s_tools, build_tool_registry
    out = dict(history=original["history"])
    start = original.get("inventory")
    if not start or not start["walk"]:
        return out
    path, case, n, *_ = rec
    trace = read(path)
    k = start["at"] + 1
    steps = [s for s in trace["steps"][:n-1] if s["action_type"]=="tool"][:k]
    if len(steps)<k:
        return out
    tools = create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                             system="boutique", fault_category=case[0])
    out["inventory"] = branch(steps,trace["metadata"]["namespace"],rt,rules,
                              tools,build_tool_registry(tools),"inventory")
    return out


def examine(pool,grade):
    good = [p for p in pool if grade(p)["JRA"]]
    other = [p for p in pool if not grade(p)["JRA"]]
    return dict(obj=any(grade(p)["CA"] for p in pool), flags=[p["flags"] for p in good],
                other=len(other), rival_bm=sum(map(bm,other)),
                rival_bml=sum(p["flags"][:3]==["supported"]*3 for p in other))


def exposed(v, grade):
    c,detail = compare(v,"inventory",grade)
    b = v.get("inventory",{})
    if b.get("walk"):
        t = examine(b["walk"][-1]["pool"],grade)
        detail["terminal"] = t
        c.update(rival_bm=int(bool(t["rival_bm"])),rival_bml=int(bool(t["rival_bml"])),
                 terminal_bml=int(any(f[:3]==["supported"]*3 for f in t["flags"])),
                 busy=int(bool(b["menus"][0]["menu"])))
    return c,detail


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _,records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            base = [replay(r,rt,rules) for r in records]
            need(digest(dump(base))==BASE,"Phase 71 changed")
            paths = [variants(r,b,rt,rules) for r,b in zip(records,base,strict=True)]
            need(digest(dump(paths))==FIRST,"Immediate branch changed")
            later = [delay(r,v,rt,rules) for r,v in zip(records,paths,strict=True)]
    print("AUDIT72 freeze",dump(dict(base=BASE,immediate=FIRST,delay=digest(dump(later)))),flush=True)
    sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
    from evaluation import load_ground_truth, prediction_scores
    counts, cases = defaultdict(Counter),defaultdict(set)
    wrong = losses = 0
    for b,v,w in zip(base,paths,later,strict=True):
        case = b["case"]
        label = load_ground_truth(REPO/"process-label/boutique"/case[0],case[1])
        need(label.get("fault_object") and label.get("root_cause"),"Missing label")
        def grade(p):
            return prediction_scores([p],label)
        lead = grade(b["draft"][0])
        group = "correct" if lead["JRA"] else "mechanism" if lead["CA"] else "object"
        detail = dict(group=group,binding=b["binding"])
        loss = False
        for name,probe in [("immediate",v),("delay",w)]:
            c,detail[name] = exposed(probe,grade)
            loss |= any(c[x] for x in ("loss_obj","loss_joint","loss_bm"))
            if name=="delay" and probe.get("inventory"):
                detail["intervening"] = probe["history"][probe["inventory"]["at"]-1]["action"]
            for tag in ("all",group):
                key = name+"_"+tag
                counts[key].update(c)
                for field in ("read","gain_joint","gain_bm","loss_obj","rival_bm","terminal_bml"):
                    if c[field]:
                        cases[key,field].add(case)
        if group=="object":
            wrong += 1
            print("AUDIT72 trace"+str(wrong),dump(detail))
        if loss:
            losses += 1
            detail["history"] = [dict(action=p["action"],status=p["status"],**examine(p["pool"],grade))
                                 for p in v["history"]]
            detail["accepted"] = bool(b["final"])
            detail["final_joint"] = bool(b["final"] and grade(b["final"])["JRA"])
            print("AUDIT72 loss"+str(losses),dump(detail))
    need(wrong==6 and counts["immediate_all"]["loss_obj"]==2,"Unexpected cohorts")
    for key,c in counts.items():
        c.update({"cases_"+f:len(s) for (tag,f),s in cases.items() if tag==key})
        print("AUDIT72",key,dump(c))


if __name__=="__main__":
    main()
