"""Fixture-only native delivery and conditional follow-up. Never send a live request."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from functools import partial
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

from replay98 import (REPO, registry, stage, engine, need, PlacementLedger, bound,
                      cdea_integrated as v3, canonical, run, tag)
import replay93 as fixture
from remind99 import Reminders, ARMS, MARK, notice, current, key as check_key


def play(record, folder, active=None):
    """Reuse phase 93's native call, canary, tool binding and frozen answer checks for v3."""
    reminders = Reminders()
    standard = v3.advance
    def advance(acc, history, **opts):
        text = standard(acc, history, **opts)
        added = reminders.update(acc, history, active)
        need(not (text and added), "Competing notices")
        return text + added

    version = NS(POLICY=v3.ADDRESS_POLICY, verify=partial(v3.verify, address=True))
    with patch.object(fixture, "new", version), patch.object(
            fixture, "execute", partial(fixture.execute, address_guidance=True)), patch.object(
            v3, "advance", advance):
        info, steps = fixture.replay(record, folder, True)
    return reminders, info, steps


def paired(record, folder):
    tracker, info, steps = play(record, folder/"base")
    need(all(MARK not in s["prompt"] for s in steps), "Unexpected base notice")
    # Dispatch every treatment that would change an input. Shadow zeroes never incur a rerun.
    for arm in ARMS:
        if not tracker.events[arm]:
            continue
        active, trial, seq = play(record, folder/arm, arm)
        need(active.events == tracker.events and info == trial, "Decision drift")
        expected = {e["request"]:e for e in active.events[arm]}
        for i,(s,t) in enumerate(zip(steps,seq,strict=True),1):
            need(fixture.signature(s)==fixture.signature(t) and
                 s["raw_model_output"]==t["raw_model_output"], "Historical action drift")
            event = expected.get(i)
            delta = notice(event) if event else ""
            need(t["prompt"] == s["prompt"].removesuffix(fixture.REMINDER)+delta+fixture.REMINDER,
                 "Model-facing text drift")
            if event:
                fixture.check_source(seq,t,event["refs"])
    return tracker, info, steps


def trajectory(row):
    return [s for s in row if s["action_type"]=="tool"]


def branch(prefix, event, ns, reg, rt, rules, *, early=False):
    """Hypothetical adherence, no further reminders. Re-plan after each read."""
    acc = NS(ledger=PlacementLedger(ns, rt.component, rules), registry=reg,records=[])
    history = []
    def append(item):
        step = NS(**dict({"prompt":""}, **item))
        history.append(step)
        if step.action_type=="tool":
            acc.ledger.append(step)
        v3.advance(acc, history, address=True)
    for item in prefix:
        append(item)
    if early:
        original = acc.records[-1]
        need(original["reason"]=="offer" and
             check_key(original["packet"],reg,ns)==event["action"],"Different original check")
    else:
        candidate = current(acc, history)
        need(candidate and candidate[1]==event, "Prefix did not independently regenerate this reminder")
    key = event["action"]
    reads, states = [], [bound(acc.ledger)]
    for _ in range(3):
        item = run(key, reg, history[-1].step_id+1)
        reads.append(item)
        if item["error"]:
            break
        append(item)
        states.append(bound(acc.ledger))
        row = acc.records[-1]
        if row["reason"]!="offer":
            break
        wire = row["packet"]["check"]
        key = canonical(wire["tool"],wire["arguments"],reg,ns)
        need(key and all(canonical(e["tool"],e["args"],reg,ns)!=key
                         for e in acc.ledger.entries), "Unsafe follow-up")
    return reads,states


def collect(records,root,rt):
    sessions = []
    rules = rt.component.load_rules()
    for i,record in enumerate(records,1):
        tracker,info,steps = paired(record,root/str(i))
        raw = fixture.read(record[0])
        ns = raw["metadata"]["namespace"]
        reg = registry(record[1])
        exact = record[-1]=="exact_receipt" and not info["drift"] and all(
            not s.get("error") for s in trajectory(steps))
        paths = {}
        events = {e["request"]:e for a in ARMS for e in tracker.events[a]}
        if exact:
            ledger = PlacementLedger(ns,rt.component,rules)
            progress = [bound(ledger)]
            for s in trajectory(steps):
                ledger.append(NS(**s))
                progress.append(bound(ledger))
            with fixture.metadata_canary(REPO/"benchmark/boutique"/record[1][0]/record[1][1]) as guard:
                for request,e in events.items():
                    fork = request-1
                    reads,states = branch(steps[:fork],e,ns,reg,rt,rules)
                    later = [canonical(s["action_name"],s["action_input"],reg,ns)
                             for s in trajectory(steps[fork:])]
                    early = branch(steps[:e["offered"]-1],e,ns,reg,rt,rules,early=True)
                    paths[request] = (reads,states,progress,later,early)
            need(not guard["label_read_attempts"],"Label access during branch")
        sessions.append((i,record,info,steps,tracker,paths,exact))
    return sessions


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True)


def freeze(sessions):
    # Include actual follow-up observations and ledger states in the commitment, not in public rows.
    return sha256(encode([(i, tracker.events, tracker.hits, paths)
                          for i,_,_,_,tracker,paths,_ in sessions]).encode()).hexdigest()


def grade(session):
    from evaluation import (agent_trajectory, evaluate_trajectory, load_ground_truth,
                            load_process_annotation, prediction_scores)
    i, rec, info, steps, tracker, paths, exact = session
    _, case, _, draft, _, _ = rec
    folder = REPO/"process-label/boutique"/case[0]
    label = load_ground_truth(folder,case[1])
    ann = load_process_annotation(folder,case[1])
    def joint(values):
        for identity in values:
            cause,sep,obj = identity.partition("@")
            if sep and prediction_scores([dict(fault_object=obj, root_cause=cause)],label)["JRA"]:
                return True
        return False

    def evidence(seq):
        ev = evaluate_trajectory(ann,agent_trajectory(dict(steps=seq)))
        return {k:v.tool_name for k,v in ev.established.items() if k not in ev.manual_review_milestones}

    def milestones(seq):
        return set(evidence(seq))

    full = milestones(trajectory(steps))
    def describe(e):
        req = e["request"]
        result = dict(request=req,original=e["offered"],refs=e["refs"],status=e["status"],
                      action=tag(e["action"]),goals=e["goals"],chars=len(notice(e)),
                      trigger=steps[req-2]["action_name"])
        if not exact:
            return result
        reads,states,progress,later,(early_reads,early_states) = paths[req]
        before = trajectory(steps[:req-1])
        n = len(before)
        need(progress[n] == states[0],"Ledger divergence")
        after = milestones(before+[x for x in reads if not x["error"]])
        size = min(len(later),len(reads))
        tied = milestones(before+[x for x in reads[:size] if not x["error"]])
        sources = evidence(trajectory(steps)[:n+size])
        natural = set(sources)
        result.update(
            equal_missing_sources=sorted(sources[k] for k in natural-tied),
            early_reads=len(early_reads),early_joint=joint(early_states[-1]),
            early_same=([fixture.signature(s)[1:] for s in reads] ==
                        [fixture.signature(s)[1:] for s in early_reads]),
            remaining=len(later),same_next=bool(later and later[0]==e["action"]),
            same_later=e["action"] in later,reads=len(reads),failed=bool(reads[-1]["error"]),
            gained=len(after-milestones(before)), extra=len(after-full), lost=len(full-after),
            joint_before=joint(states[0]),joint_historical=joint(progress[-1]),
            joint_branch=joint(states[-1]),
            same_length=size,more=len(tied-natural),less=len(natural-tied),
            joint_probe_at_equal=joint(states[min(size,len(states)-1)]),
            joint_history_at_equal=joint(progress[n+size]))
        return result
    return dict(trace=i,family=case[0],correct=bool(prediction_scores(draft[:1],label)["JRA"]),
                tools=info["tools"],requests=len(steps),short=info["short"],drift=len(info["drift"]),
                exact=exact,eligible=tracker.hits,
                arms={a:[describe(e) for e in tracker.events[a]] for a in ARMS})


def report(rows,arm):
    count = Counter()
    for r in rows:
        events = r["arms"][arm]
        count.update(eligible=r["eligible"][arm],reminders=len(events),
                     chars=sum(e["chars"] for e in events))
        if not events:
            continue
        count.update(traces=1)
        if not r["exact"]:
            continue
        # Only the first fork represents a distinct trajectory in the outcome table.
        e = events[0]
        new = e["joint_branch"] and not e["joint_historical"] and not e["joint_before"]
        count.update(exact=1,reads=e["reads"],failed=e["failed"],same_next=e["same_next"],
                     same_later=e["same_later"],terminal=not e["remaining"],
                     gained=bool(e["gained"]),extra=bool(e["extra"]),lost=bool(e["lost"]),
                     added_joint=new,lost_joint=e["joint_historical"] and not e["joint_branch"],
                     earlier_same=e["early_same"],new_also_early=new and e["early_joint"],
                     only_after=new and not e["early_joint"],
                     neither=not new and not e["extra"],equal=bool(e["same_length"]),
                     more=bool(e["more"]),less=bool(e["less"]),
                     mixed=bool(e["more"] and e["less"]),
                     joint_ahead=e["joint_probe_at_equal"] and not e["joint_history_at_equal"],
                     joint_behind=e["joint_history_at_equal"] and not e["joint_probe_at_equal"])
    return dict(count)


def main():
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        need(len(records)==139,"Changed archive")
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            sessions = collect(records,root,rt)
            signature = freeze(sessions)
        rows = [grade(s) for s in sessions]
    groups = {"all":rows, "right":[r for r in rows if r["correct"]],
              "wrong":[r for r in rows if not r["correct"]]}
    stats = {group:{a:report(data,a) for a in ARMS} for group,data in groups.items()}
    for arm in ARMS:
        for group,data in groups.items():
            stats[group][arm]["cases"] = len({records[r["trace"]-1][1] for r in data if r["arms"][arm]})
    totals = dict(drift_traces=sum(bool(r["drift"]) for r in rows),
                  traces=len(rows),cases=len({r[1] for r in records}),
                  **{k:sum(r[k] for r in rows) for k in ("tools","requests","short","drift","exact")})
    return dict(totals=totals,stats=stats,frozen=signature,rows=rows)


if __name__=="__main__":
    result = main()
    rows = result.pop("rows")
    print(json.dumps(result,sort_keys=True,indent=2)[:-1].rstrip()+',\n  "rows": [')
    print(",\n".join("    "+encode(r) for r in rows))
    print("  ]\n}")
