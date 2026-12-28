"""Common historical horizons, process evidence, and adverse trace audit. No policy changes."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

from prefix_creation import (stage, replay, variants, read, engine, REPO, digest, dump, need, gap,
                             point, code, bm, BASE)
from prefix_delay import FIRST, delay
from object_counterexamples import family, mentions
from object_trajectory import kind

LATER = "b15eea85c3a7077e14084629f54032e4e5ba50d9f064090a6d7da6e30e9ff587"
ARMS = ("native","early","delay","defer_busy")


def tool_steps(rec):
    return [s for s in read(rec[0])["steps"][:rec[2]-1] if s["action_type"]=="tool"]


def capture(rec, rt, rules):
    """Observe the existing reader. Keep the actual call and raw response only in memory."""
    calls = {}
    original = gap.read_once

    def observed(ledger,registry,wire):
        raw,e = original(ledger,registry,wire)
        ref = point(e["tool"],e["args"],raw,e["status"],[],registry,ledger.namespace)["receipt"]
        need(ref is not None,"Unobserved branch action")
        step = dict(action_type="tool",action_name=e["tool"],action_input=e["args"],observation=raw)
        need(calls.setdefault(ref,step)==step,"Ambiguous replay receipt")
        return raw,e

    def inspect(ledger,registry,wire):
        raw,e = observed(ledger,registry,wire)
        prefix = [x["step"] for x in ledger.entries]
        facts = []
        for c,info in gap.candidate_view(ledger,[]):
            if not all(c.conditions[k].value=="supported" for k in "BM"):
                continue
            events = info.get("recorded_rejections") or []
            cause,_,obj = c.identity.partition("@")
            facts.append(dict(root_cause=cause,fault_object=obj,
                flags=[c.conditions[k].value for k in "BMLX"],
                refs={k:sorted(prefix.index(i)+1 for i in v["positive"] if i in prefix)
                      for k,v in info.get("conditions",{}).items()},
                validator=info.get("validator"),event_count=len(events),
                matched_events=[dict(older=ev.get("definitely_older_than_an_observed_rejection"),
                                     ages=ev.get("last_displayed_age_seconds"))
                                for ev in events if cause in ev.get("mechanisms",[])],
                recent_unknown=sum(not ev.get("mechanisms") and not
                    ev.get("definitely_older_than_an_observed_rejection") for ev in events)))
        details[tuple(prefix)] = facts
        return raw,e

    def facts_for(v):
        b = v.get("inventory",{})
        if not b.get("walk"):
            return []
        ids = [s["step_id"] for s in steps[:b["at"]]]
        for _ in b["walk"]:
            ids.append(min([0]+ids)-1)
        facts = details[tuple(ids)]
        need(sorted(x["root_cause"]+"@"+x["fault_object"] for x in facts)==
             sorted(x["root_cause"]+"@"+x["fault_object"] for x in b["walk"][-1]["pool"] if bm(x)),
             "Binding of B/M findings changed")
        return facts

    steps, details = tool_steps(rec),{}
    base = replay(rec,rt,rules)
    with patch.object(gap,"read_once",inspect):
        early = variants(rec,base,rt,rules)
        a = facts_for(early)
        details.clear()
        late = delay(rec,early,rt,rules)
        b = facts_for(late)
    return base,early,late,calls,dict(early=a,delay=b)


def window(early,late,arm,h):
    """Cap at observed length for evaluation only. No native suffix after a divergence."""
    hist = early["history"]
    k = early.get("inventory",{}).get("at",len(hist))
    end = min(k+h,len(hist))
    probe = (early if arm=="early" else late).get("inventory",{})
    fallback = arm=="native" or not probe.get("walk") or probe["at"]>=end
    if not fallback and arm=="defer_busy" and probe["menus"][0]["menu"]:
        fallback = True
    if fallback:
        return end,[]
    return probe["at"],probe["walk"][:end-probe["at"]]


def flags(pool,grade):
    good = [p for p in pool if grade(p)["JRA"]]
    return dict(obj=any(grade(p)["CA"] for p in pool),joint=bool(good),bm=any(map(bm,good)),
                bml=any(p["flags"][:3]==["supported"]*3 for p in good),
                rival=any(bm(p) and not grade(p)["JRA"] for p in pool))


def score(annotation,steps):
    from evaluation import agent_trajectory, evaluate_trajectory
    return evaluate_trajectory(annotation,agent_trajectory({"steps":steps}))


def metrics(rec,v,w,calls,ann,grade):
    steps, hist = tool_steps(rec),v["history"]
    k = v.get("inventory",{}).get("at",len(hist))
    scores,result = {},{}
    for h in (1,2,3,4):
        row = {}
        for arm in ARMS:
            upto,walk = window(v,w,arm,h)
            path = hist[:upto]+walk
            key = (upto,tuple(x["receipt"] for x in walk))
            if key not in scores:
                data = steps[:upto]+[calls[x["receipt"]] for x in walk]
                proc = score(ann,data)
                scores[key] = dict(flags(path[-1]["pool"] if path else [],grade),
                                 complete=bool(proc.process_complete),mc=proc.milestone_coverage,
                                 ordered=proc.evidence_order_coverage,reads=len(path)-k,extra=len(walk),
                                 manual=bool(proc.manual_review_milestones))
            row[arm] = scores[key]
        result[h] = row
    return result


def delta(a,b):
    d = Counter(n=1,reads=a["reads"],extra=a["extra"],intervened=int(a["extra"]>0))
    for field in ("obj","joint","bm","bml","rival","complete","mc","ordered","manual"):
        x,y = a[field],b[field]
        d[field] = x
        if x!=y:
            d[("more_" if x>y else "less_")+field] = 1
    return d


def tags(text):
    return sorted(set(re.findall(r"(?i)[a-z]+",(text or "").lower())) & set(
        "account quota memory cpu pod service missing denied error fail failure connection refused "
        "unavailable timeout deadline dns name resolve resolution lookup host address port wrong mismatch "
        "config configuration incorrect invalid endpoint dependency env variable environment network "
        "policy block blocked loss delay latency packet corrupt bandwidth route traffic injection "
        "proxy exception application code logic retry request rpc grpc reset unreachable overload "
        "target server client downstream upstream crash limit resource drop duplicate partition "
        "database slow pressure stress scale replica replicas zero deployment container image "
        "registry path internal external data not found unknown unimplemented".split()))


def role(a,obj,lead):
    name = a.get("service_name") or a.get("app_name") or a.get("name")
    if not name:
        return "-"
    return "expected" if name==obj else "lead" if name==lead else "other"


def profile(rec,base,ann,grade,truth,lead,shared):
    """Ordinal milestone IDs only. No application names, raw logs or model text exported."""
    steps = tool_steps(rec)
    obj = truth["fault_object"].partition("/")[2]
    src = lead["fault_object"].partition("/")[2]
    route = []
    for step,t in zip(steps,base["timeline"],strict=True):
        raw,args = step.get("observation") or "",step.get("action_input") or {}
        sig = digest(dump([step["action_name"],args,raw]))
        share = shared.setdefault(sig,len(shared)+1)
        row = dict(tool=code(step["action_name"],args),target=role(args,obj,src),receipt=share,
                   status=t["status"],expected=mentions(raw,truth["fault_object"]),
                   lead=mentions(raw,lead["fault_object"]))
        if step["action_name"] in ("GetErrorLogs","GetRecentLogs","CheckServiceConnectivity","GetAlerts"):
            row["signals"] = tags(raw)
        route.append(row)
    s = score(ann,steps)
    for idx,m in enumerate(ann.milestones,1):
        hit = s.established.get(m.milestone_id)
        if hit:
            route[hit.step_index].setdefault("milestones",[]).append(idx)
    draft = [dict(obj=bool(grade(p)["CA"]),mechanism=bool(grade(p)["FA"]),
                  same_lead=p["fault_object"]==lead["fault_object"],tags=tags(p["root_cause"]),
                  family=family(p["root_cause"])) for p in base["draft"]]
    return dict(route=route,actions=base["actions"],draft=draft,later_tools=base["later_tools"],
                covered=s.milestone_coverage,ordered=s.evidence_order_coverage,
                manual=len(s.manual_review_milestones),complete=bool(s.process_complete),
                submitted=bool(base["final"]),final_joint=bool(base["final"] and grade(base["final"])["JRA"]))


def rival_detail(p,grade):
    return dict({k:v for k,v in p.items() if k not in ("fault_object","root_cause")},
                kind=kind(p["fault_object"]),family=family(p["root_cause"]),tags=tags(p["root_cause"]),
                correct_obj=bool(grade(p)["CA"]),correct_mechanism=bool(grade(p)["FA"]))


def main():
    # Keep the staged archive available for post-freeze evaluation.
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _,records = stage(Path(d))
        with engine(REPO) as rt:
            rules = rt.component.load_rules()
            data = [capture(rec,rt,rules) for rec in records]
        hashes = [digest(dump([r[i] for r in data])) for i in (0,1,2)]
        need(hashes==[BASE,FIRST,LATER],"Historical binding changed")
        out = dict(freeze=dict(hashes=hashes,observations=digest(dump([r[3:] for r in data]))))
        sys.path.insert(0,str(REPO/"agents/cloudops_skill_agent"))
        from evaluation import load_ground_truth, prediction_scores, load_process_annotation
        totals, cases, flow = defaultdict(Counter),defaultdict(set),Counter()
        app = rivals = 0
        for rec,(b,v,w,calls,details) in zip(records,data,strict=True):
            case = b["case"]
            root = REPO/"process-label/boutique"/case[0]
            label = load_ground_truth(root,case[1])
            need(label.get("fault_object") and label.get("root_cause"),"Missing label")
            def grade(p):
                return prediction_scores([p],label)
            lead = b["draft"][0]
            g = grade(lead)
            group = "correct" if g["JRA"] else "mechanism" if g["CA"] else "object"
            flow["n"] += 1
            active = v.get("inventory",{}).get("walk")
            if not active:
                flow["unchanged"] += 1
                continue
            flow["active"] += 1
            left = len(v["history"])-v["inventory"]["at"]
            flow["remaining_"+str(min(left,4))] += 1
            ann = load_process_annotation(root,case[1])
            ms = metrics(rec,v,w,calls,ann,grade)
            def add(key,a,z):
                changes = delta(a,z)
                totals[key].update(changes)
                for field in ("n","more_joint","more_bml","less_bml","less_obj","less_mc","more_mc"):
                    if changes[field]:
                        cases[key,field].add(case)
            for h,row in ms.items():
                for name,x in row.items():
                    add(name+str(h),x,row["native"])
                    if h in (3,4):
                        add(name+str(h)+"_"+group,x,row["native"])
                        if left>=h:
                            add(name+str(h)+"_full",x,row["native"])
                add("delay_vs_early"+str(h),row["delay"],row["early"])
            if not g["CA"] and kind(label["fault_object"])=="app":
                app += 1
                shared = {}
                out["app"] = dict(family=family(label["root_cause"]),tags=tags(label["root_cause"]),
                    tools=[dict(single=[u.tool_name for u in m.admissible_tool_uses],
                                groups=[[u.tool_name for u in group.tool_uses] for group in m.admissible_evidence_groups])
                           for m in ann.milestones])
                samples = [(rec,b)]+[(s,r[0]) for s,r in zip(records,data,strict=True)
                                      if r[0] is not b and r[0]["case"]==case]
                for i,(s,r) in enumerate(samples):
                    out["app"+str(i)] = profile(s,r,ann,grade,label,lead,shared)
            if any(not grade(p)["JRA"] for ps in details.values() for p in ps):
                rivals += 1
                out["rival"+str(rivals)] = dict(group=group,expected=tags(label["root_cause"]),
                    expected_family=family(label["root_cause"]),expected_kind=kind(label["fault_object"]),
                    timeline=profile(rec,b,ann,grade,label,lead,{}),
                    branches={key:dict(details=[rival_detail(p,grade) for p in ps],
                        at=probe["inventory"]["at"],actions=[p["action"] for p in probe["inventory"]["walk"]])
                        for (key,ps),probe in zip(details.items(),[v,w],strict=True) if ps})
            if any(ms[4][arm]["mc"]<ms[4]["native"]["mc"] for arm in ARMS):
                flow["mc_loss"] += 1
                out["loss"+str(flow["mc_loss"])] = dict(group=group,remaining=left,
                    original=[x["action"] for x in v["history"][v["inventory"]["at"]:][:4]],
                    outcomes=ms[4])
        need(app==1 and flow["active"]==38 and flow["n"]==139,"Cohort changed")
        out["flow"] = dict(flow,rivals=rivals)
        for key,c in totals.items():
            c.update({"cases_"+f:len(s) for (tag,f),s in cases.items() if tag==key})
            out[key] = c
    for key,value in out.items():
        print("AUDIT73",key,dump(value))


if __name__=="__main__":
    main()
