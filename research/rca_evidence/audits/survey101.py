"""Phase 101.1, v3 action opportunity audit. Never feed a probe or score back into a decision."""
from collections import Counter, defaultdict
from contextlib import nullcontext, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from replay99 import REPO, stage, engine, fixture, play, need, registry, canonical, trajectory
from opportunities98 import options, run, tag
from cdea_gap_guidance import render
from cdea_state_summary import MARK

BASE = REPO / "research/rca_evidence"


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",",":"), ensure_ascii=True)


def sha(s):
    return sha256(s.encode()).hexdigest()


def observe(case, ns, steps, advice):
    """At each request, record legal queries from the prefix only. Execute off-trajectory."""
    need((REPO/"benchmark"/"boutique"/case[0]/case[1]/"raw_data/logs.json").is_file(),
         "Historical and alternative reads require the complete log snapshot")
    reg = registry(case)
    def key(check):
        return canonical(check["tool"],check["arguments"],reg,ns)
    prefix, events, taken = [], [], []
    frontier, offered, pool = defaultdict(list), defaultdict(list), {}
    records = {r["request"]:r for r in advice}
    for i,s in enumerate(steps,1):
        row = records.get(i,{})
        packet = row.get("packet") or {}
        if packet:
            need(render(packet) in s["prompt"],"Unbound offer")
            fixture.check_source(steps,s,packet["refs"])
        for entry in row.get("frontier",[]):
            if entry.get("check"):
                action = key(entry["check"])
                if action:
                    frontier[action].append(i)
        if packet.get("check"):
            action = key(packet["check"])
            need(action is not None, "Invalid proposal")
            offered[action].append(i)
            events.append((i,action,packet["goals"],packet["other_open_goals"],
                           row["reason"],MARK in s["prompt"]))
        for a in options(prefix,ns,reg):
            pool.setdefault(a,i)
        if s["action_type"]=="tool":
            prefix.append(s)
            taken.append(canonical(s["action_name"],s["action_input"],reg,ns))
        else:
            taken.append(None)
    for a,positions in frontier.items():
        pool[a] = min(pool.get(a,positions[0]),positions[0])
    probes = {}
    for a,start in sorted(pool.items()):
        if a not in taken:
            probes[a] = run(a,reg,len(steps))
    return dict(pool=pool, frontier=frontier, offered=offered, events=events, taken=taken, probes=probes)


def commitment(infos):
    return sha(encode([dict(actions=q["taken"],offers=q["events"],
                     pool=[(a,v,q["frontier"].get(a,[]),q["probes"].get(a)) for a,v in sorted(q["pool"].items())])
                        if q else None for q in infos]))


def grade(case, steps, q):
    from evaluation import load_process_annotation,agent_trajectory,evaluate_trajectory
    ann = load_process_annotation(REPO/"process-label"/"boutique"/case[0],case[1])
    def score(seq):
        return evaluate_trajectory(ann,agent_trajectory(dict(steps=seq)))
    def auto(e):
        return set(e.established_ids)-set(e.manual_review_milestones)
    def metrics(e):
        return [round(e.milestone_coverage,5),int(e.process_complete),round(e.evidence_order_coverage,5)]
    original = trajectory(steps)
    before = score(original)
    result = dict(base=metrics(before),requests=len(steps),tools=len(original))
    if q is None:
        return result
    events = []
    for i,a,goals,other,reason,has_summary in q["events"]:
        s = steps[i-1]
        match = q["taken"][i-1]==a
        outcome = "match" if match else s["action_type"]
        current = trajectory(steps[:i-1])
        added = len(auto(score(current+[s]))-auto(score(current))) if s["action_type"]=="tool" else 0
        events.append([i,goals,other,reason,tag(a),outcome,a in q["taken"][i:],added,int(has_summary)])
    useful = []
    valid = distinct = 0
    for a,probe in q["probes"].items():
        if probe["error"]:
            continue
        valid+=1
        if any(s["observation"]==probe["observation"] for s in original):
            continue
        distinct+=1
        last = score(original+[probe])
        gain = auto(last)-auto(before)
        closes = not before.process_complete and last.process_complete and not last.manual_review_milestones
        if not gain and not closes:
            continue
        start = q["pool"][a]
        first = q["frontier"].get(a,[])
        sent = q["offered"].get(a,[])
        pos = len(trajectory(steps[:start-1]))
        early = score(original[:pos]+[probe]+original[pos:])
        useful.append(dict(action=tag(a),legal=start,frontier=first,shown=sent,
                           added=len(gain),closes=closes,late=metrics(last),early=metrics(early)))
    result.update(events=events,untaken=len(q["probes"]),valid=valid,distinct=distinct,useful=useful)
    return result


def stats(rows):
    out = Counter()
    for r in rows:
        out.update(traces=1,requests=r["requests"],tools=r["tools"],incomplete=1-r["base"][1])
        if "events" not in r:
            continue
        ev = r["events"]
        hits = r["useful"]
        closes = [x for x in hits if x["closes"]]
        out.update(offers=len(ev),matched=sum(e[5]=="match" for e in ev),
                   at_submit=sum(e[5]=="submit" for e in ev),
                   useful=int(bool(hits)),closes=int(bool(closes)),untried=r["untaken"],
                   valid=r["valid"],distinct=r["distinct"])
        for prefix,items in [("gain",hits),("close",closes)]:
            if items:
                bucket = "shown" if any(x["shown"] for x in items) else (
                    "frontier_only" if any(x["frontier"] for x in items) else "outside")
                out[prefix+"_"+bucket]+=1
    return dict(out)


def historical():
    expected = fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    sessions = []
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        folder = Path(d)
        _,records = stage(folder)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            for record,ref in zip(records,expected,strict=True):
                ident = ref["trace"]
                _,info,steps = play(record,folder/str(ident))
                need([sha(s["prompt"]) for s in steps]==[x["a"] for x in ref["rows"]],"v3 input drift")
                exact = record[-1]=="exact_receipt" and not info["drift"] and not any(
                    s.get("error") for s in trajectory(steps))
                need(exact==ref["exact"] and info["short"]==ref["short"],"Cohort drift")
                q = None
                if exact:
                    case = record[1]
                    ns = fixture.read(record[0])["metadata"]["namespace"]
                    with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
                        q = observe(case,ns,steps,fixture.read(folder/str(ident)/"advice.json"))
                    need(not guard["label_read_attempts"],"Probe isolation")
                sessions.append((record[1],steps,q,ref))
    frozen = commitment([s[2] for s in sessions])
    rows = [dict(**{k:ref[k] for k in ("trace","family","group","exact","short","correct")},
                 **grade(case,steps,q)) for case,steps,q,ref in sessions]
    exact = [r for r in rows if r["exact"]]
    full = [r for r in exact if not r["short"]]
    need((len(rows),len(exact),len(full))==(139,136,131),"Unexpected panel")
    return dict(frozen=frozen,all=stats(rows),exact=stats(exact),full=stats(full),rows=rows)


if __name__=="__main__":
    print(encode(historical()))
