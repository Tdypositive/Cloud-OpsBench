"""Check uncollected milestones at the first draft, with no model or Submit intervention."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
from replay97 import REPO, stage, read, need, build_tool_registry, create_k8s_tools, snapshot
from inventory97 import engine, PlacementLedger, cdea_integrated
from opportunities98 import linked, canonical, options, run, scope, tag


def pending(records):
    """Only the current revalidated frontier may renew a previously suppressed check."""
    if not records:
        return None
    last = records[-1]
    if last["reason"] == "offer":
        return last["packet"]
    if last["reason"] != "unchanged" or not last["frontier"]:
        return None
    row = last["frontier"][0]
    if not row.get("check"):
        return None
    if any(old["reason"]=="offer" and cdea_integrated.repeated(old["packet"],row)
           for old in records[:-1]):
        return row
    return None


def refresh(acc, history):
    if not acc.records or acc.records[-1]["reason"] != "no_new_receipt":
        return pending(acc.records)
    # The last tool did not supply usable evidence. Recompute without promoting it.
    rows, reason = cdea_integrated.decide(acc.ledger, acc.registry, address=True)
    if reason != "offer" or not rows:
        return None
    refs = set(rows[0]["refs"])
    if not refs or not refs <= cdea_integrated.usable_refs(acc.ledger):
        return None
    for e,s in zip(acc.ledger.entries, history, strict=True):
        if e["step"] in refs and not cdea_integrated.matches(
                e,s.action_name,s.action_input,s.observation,s.error):
            return None
    return pending(acc.records[:-1]+[dict(reason="unchanged",frontier=rows)])


def bound(ledger):
    return sorted({c.identity for c,_ in ledger.evaluated
                   if all(c.conditions.get(k)=="supported" for k in "BM")})


def plan(prefix, ns, reg, rt, rules):
    """Replay the actual historical tool path and test a single renewal at the boundary."""
    acc = SimpleNamespace(ledger=PlacementLedger(ns, rt.component, rules), registry=reg, records=[])
    history, trail = [], []
    def append(s):
        step = SimpleNamespace(**dict({"prompt":""}, **s))
        history.append(step)
        acc.ledger.append(step)
        cdea_integrated.advance(acc, history, address=True)
    for step in prefix:
        append(step)
    initial = acc.records[-1]["reason"] if acc.records else "empty"
    states = [bound(acc.ledger)]
    for i in range(3):
        packet = refresh(acc,history) if i==0 else acc.records[-1]["packet"]
        if not packet or not packet.get("check"):
            break
        wire = packet["check"]
        key = canonical(wire["tool"], wire["arguments"], reg, ns)
        need(key is not None and key not in {canonical(s.action_name,s.action_input or {},reg,ns)
                                             for s in history},"invalid planner action")
        step = run(key,reg,history[-1].step_id+1)
        trail.append((key,packet["goals"],step))
        if step["error"]:
            break
        append(step)
        states.append(bound(acc.ledger))
    return initial,trail,states


def registry(case):
    return build_tool_registry(create_k8s_tools(str(REPO/"benchmark/boutique"/case[0]/case[1]),
                                                fault_category=case[0]))


def template_check(prefix,ns,reg,rt,rules,links):
    """Exercise the existing comparison AND actual delivery gate on the same receipt."""
    from cdea_address_comparison import compare
    candidates = [a for a in links if a[0]=="GetAppYAML"]
    if len(candidates)!=1:
        return None
    step = run(candidates[0],reg,prefix[-1]["step_id"]+1)
    if step["error"]:
        return dict(usable=False)
    acc = SimpleNamespace(ledger=PlacementLedger(ns,rt.component,rules),registry=reg,records=[])
    history = []
    for s in prefix+[step]:
        history.append(SimpleNamespace(**dict({"prompt":""},**s)))
        acc.ledger.append(history[-1])
        cdea_integrated.advance(acc,history,address=True)
    comparison = compare(acc.ledger)
    packet = acc.records[-1]["packet"] or {}
    return dict(usable=True,compared=bool(comparison),
                emitted=bool(comparison and comparison.items() <= packet.items()),
                reason=acc.records[-1]["reason"])


def gather(records):
    experiments = []
    with engine(REPO) as rt:
        rules = rt.component.load_rules()
        for i,(file,case,n,draft,_,binding) in enumerate(records,1):
            trace = read(file)
            prefix = [s for s in trace["steps"][:n-1] if s["action_type"]=="tool"]
            ns, reg = trace["metadata"]["namespace"], registry(case)
            exact = binding == "exact_receipt" and all(not s.get("error") and
                snapshot(reg,s["action_name"],s["action_input"])==s["observation"] for s in prefix)
            initial,trail,states,pool = "excluded",[],[],[]
            if exact:
                initial,trail,states = plan(prefix,ns,reg,rt,rules)
                pool = options(prefix,ns,reg,[t[0] for t in trail[:1]])
            links = linked(prefix,ns,pool) if exact else []
            check = template_check(prefix,ns,reg,rt,rules,links)
            experiments.append((i,case,draft,prefix,exact,initial,trail,states,pool,links,check))
    return experiments


def dump(x):
    return json.dumps(x,sort_keys=True,ensure_ascii=True)


def measure(experiments):
    from evaluation import load_process_annotation,agent_trajectory,evaluate_trajectory,load_ground_truth,prediction_scores
    rows = []
    for i,case,draft,prefix,exact,initial,trail,states,pool,links,check in experiments:
        p = REPO/"process-label/boutique"/case[0]
        ann = load_process_annotation(p,case[1])
        reg = registry(case)
        gt = load_ground_truth(p,case[1])
        correct = bool(prediction_scores(draft[:1],gt)["JRA"])
        def has_joint(state):
            for identity in state:
                cause,sep,obj = identity.partition("@")
                if sep and prediction_scores([dict(fault_object=obj,root_cause=cause)],gt)["JRA"]:
                    return True
            return False
        def grade(steps):
            return evaluate_trajectory(ann,agent_trajectory({"steps":steps}))
        before = grade(prefix)
        def diff(steps):
            after = grade(prefix+steps)
            new = (set(after.established_ids) - set(before.established_ids)
                   - set(after.manual_review_milestones))
            return new, (not before.process_complete and after.process_complete
                         and not after.manual_review_milestones)
        row = dict(trace=i,case_group=next(j for j,c,*_ in experiments if c==case),family=case[0],exact=exact,correct=correct,complete=before.process_complete,
                   missing=len(before.missing),manual=len(before.manual_review_milestones))
        if exact:
            row.update(anchored=bool(states[0]),initial=initial,baseline_bm=has_joint(states[0]),
                       add_bm=has_joint(states[-1]) and not has_joint(states[0]),
                       lose_bm=has_joint(states[0]) and not has_joint(states[-1]))
            hits, finishes, good, distinct, gains = set(),set(),set(),set(),set()
            for a in pool:
                probe = run(a,reg,prefix[-1]["step_id"]+1)
                if probe["error"]:
                    continue
                good.add(a)
                if any(probe["observation"]==s["observation"] for s in prefix):
                    continue
                distinct.add(a)
                new, finish = diff([probe])
                if new:
                    hits.add(a)
                    gains.update(new)
                if finish:
                    finishes.add(a)
            route, reads = [], []
            for key,goals,s in trail:
                if not s["error"]:
                    reads.append(s)
                new, finish = diff(reads)
                route.append(dict(action=tag(key),goals=goals,usable=not s["error"],gain=len(new),finish=finish))
            peers = [k for k in pool if trail and scope(k)==scope(trail[0][0])]
            if check:
                row["template_check"]=check
            if trail:
                need(bool(route[0]["gain"])==(trail[0][0] in hits), "planner result differed from independent read")
            row["links"] = {tag(k):int(k in hits) if k in good else None for k in links}
            row.update(pool=len(pool),observed=len(good),novel=len(distinct),hit=len(hits),gain=len(gains),
                       finish=len(finishes),hit_channels=sorted({tag(k) for k in hits}),
                       peers=len(peers),peer_hits=len(hits.intersection(peers)),route=route)
        rows.append(row)
    return rows


def summarize(rows):
    out = Counter()
    for r in rows:
        out.update(n=1,wrong=not r["correct"],missing=r["missing"],any_missing=bool(r["missing"]),
                   incomplete=not r["complete"],manual=r["manual"],exact=r["exact"])
        if not r["exact"]:
            continue
        out.update({k:r[k] for k in ("pool","observed","novel","hit","gain","finish")})
        out.update(can_gain=bool(r["hit"]),can_finish=bool(r["finish"]),
                   uniform_hit=r["hit"]/r["pool"] if r["pool"] else 0)
        if r["route"]:
            last=r["route"][-1]
            out.update(no_gain=not last['gain'] and not r['add_bm'],
                       both=bool(last["gain"]) and r["add_bm"],unusable=sum(not x["usable"] for x in r["route"]))
            out.update(add_bm=r['add_bm'],lose_bm=r['lose_bm'])
            out.update(offered=1,reads=len(r["route"]),direct=bool(r["route"][0]["gain"]),
                       direct_finish=r["route"][0]["finish"],chain=bool(last["gain"]),
                       chain_finish=last["finish"],chain_gain=last["gain"],
                       peer_chance=r["peer_hits"]/r["peers"],alternative=r["peers"]>1)
    out["cases"]=len({r["case_group"] for r in rows})
    return {k:round(v,6) for k,v in out.items()}


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        _, records = stage(Path(d))
        need(len(records)==139,"development sample changed")
        experiments = gather(records)
        frozen = [(i,exact,initial,states,[(k,g,s["error"]) for k,g,s in trail],pool,links,check)
                  for i,_,_,_,exact,initial,trail,states,pool,links,check in experiments]
        signature = sha256(dump(frozen).encode()).hexdigest()
        rows = measure(experiments)
    groups = defaultdict(list)
    for r in rows:
        if r.get("route"):
            arm = {"offer":"fresh","unchanged":"renew","no_new_receipt":"empty_last"}[r["initial"]]
            if arm!="fresh":
                groups["recovered"].append(r)
                if not r["anchored"]:
                    groups["unanchored"].append(r)
            if r["peers"]>1:
                groups["matched"].append(r)
            groups[arm].append(r)
            groups[arm+("_correct" if r["correct"] else "_wrong")].append(r)
        for k in ("all",r["family"],"correct" if r["correct"] else "wrong"):
            groups[k].append(r)
    link_summary = {}
    for name,subset in groups.items():
        relevant = [r for r in subset if r.get("links")]
        if relevant:
            link_summary[name] = dict(n=len(relevant),cases=len({r["case_group"] for r in relevant}),
                channels={t:dict(attempts=sum(t in r["links"] for r in relevant),
                              observed=sum(r["links"].get(t) is not None for r in relevant),
                              hits=sum(r["links"].get(t)==1 for r in relevant))
                          for t in sorted({t for r in relevant for t in r["links"]})})
    return dict(links=link_summary,frozen=signature,stats={k:summarize(v) for k,v in groups.items()},rows=rows)


if __name__=="__main__":
    # One line per trajectory, so GitHub diffs can identify a changed row.
    result = main()
    detail = result.pop("rows")
    print(json.dumps(result,sort_keys=True,indent=2).rstrip()[:-1].rstrip()+',\n  "rows": [')
    print(",\n".join(dump(r) for r in detail))
    print("]}")
