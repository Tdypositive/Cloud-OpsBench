"""Blind prefix admission, independent snapshot forks and post-hoc paired evaluation."""
from collections import Counter, defaultdict
from contextlib import nullcontext, redirect_stdout
from functools import partial
from inspect import signature
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
from replay_priority105 import (fixture, stage, engine, REPO, pair, need, sha, encode,
                                PlacementLedger, registry, trajectory)
from replay_supplement106 import trial
from replay98 import bound
from cdea_supplement import Supplements, canonical, POLICY, SELECTIVE_POLICY
from cdea_lifecycle import OnlineGapHistory
from native_treatment import ChargedNativeTools

ARMS = ("direct", "selective")


def acc_for(rt, rules, ns, reg):
    ledger = PlacementLedger(ns, rt.component, rules)
    ledger.gap_history = OnlineGapHistory()
    return NS(ledger=ledger, registry=reg, records=[])


def observe(acc, row, advice):
    step = NS(**row)
    acc.ledger.append(step)
    acc.ledger.gap_history.observe(acc.ledger, acc.registry)
    acc.records.append(advice)
    return step


def index(snapshot):
    return {(r["candidate"], tuple(r["scope"]), r["axis"]): r for r in snapshot}


def key(row, reg, ns):
    return canonical(row["tool"], row["arguments"], reg, ns)


def freeze(rt, rules, rec, ref, path, stats, hashes):
    from harness.context import ContextBuilder
    frames, planned, missed = pair(rec, ref, path, stats)
    hashes.append((sha(encode([f.pop("diagnostic") for f in frames])), sha(encode(frames))))
    case, ns, steps = planned[:3]
    reg = registry(case)
    advice = fixture.read(path/"off/advice.json")
    acc = acc_for(rt,rules,ns,reg)
    plans, status = [], Counter()
    for s in trajectory(steps):
        i = s["step_id"]
        last = observe(acc,s,advice[i-1])
        args = (acc, last, steps[i]["prompt"], ContextBuilder._format_step)
        a = Supplements().plan(*args)
        b = Supplements(selective=True).plan(*args)
        status[a["reason"]] += 1
        if a["reason"] != "selected":
            need(a == b, "Selective arm expanded the action set")
            continue
        need(dict(b, reason="selected", expected=None) == dict(a, expected=None), "Plan changed")
        snap = acc.ledger.gap_history.snapshot()
        plans.append(dict(native=i, direct=a, selective=b, snapshot=sha(encode(snap)),
                          action=key(a,reg,ns)))
    need(encode(acc.ledger.entries) == encode(fixture.read(path/"off/ledger.json")), "Ledger drift")
    omissions = {key(item["checks"][0],reg,ns) for _,item,_ in missed}
    return NS(trace=ref["trace"], strict=ref["exact"], case=case, ns=ns, steps=steps,
              plans=plans, status=status, advice=advice, path=path, rec=rec, omissions=omissions,
              final=acc.ledger.gap_history.snapshot(), final_bm=bound(acc.ledger))


def check_sdk(s, arm):
    """First dispatch only. Use a synthetic terminal reply on receipt divergence."""
    active = arm == "selective"
    with patch.object(fixture,"execute",partial(fixture.execute,selective_supplement=active)):
        events, branch = trial(s.rec,s.steps,s.path/arm)
    result = fixture.read(s.path/arm/"result.json")
    need(result["supplement_version"] == (SELECTIVE_POLICY if active else POLICY), "Arm mismatch")
    first = next((p for p in s.plans if p[arm]["reason"]=="selected"),None)
    if first is None:
        need(branch is None, "Unexpected trigger")
        return
    need(branch and branch[0]==first["native"],"Missed first trigger")
    for field in ("tool","arguments","targets","checks","expected"):
        need(encode(events[-1].get(field))==encode(first[arm].get(field)), "SDK action drift")
    receipt = fixture.read(s.path/arm/"observations.json")[-1]
    need(receipt["observation_sha256"]==first["digest"] and
         events[-1]["resolved"]==first["closed"], "SDK receipt drift")


def fork(rt, rules, s, p, tok):
    """One fresh ledger per prefix. Both arms share an identical potential outcome."""
    from harness.context import ContextBuilder
    from runtime.core import ToolExecutor
    i = p["native"]
    reg = registry(s.case)
    acc = acc_for(rt,rules,s.ns,reg)
    prefix = trajectory(s.steps[:i])
    for row in prefix:
        last = observe(acc,row,s.advice[row["step_id"]-1])
    ledger = acc.ledger
    before = ledger.gap_history.snapshot()
    need(sha(encode(before))==p["snapshot"],"State drift")
    old = bound(ledger)
    original = s.steps[i]["prompt"]
    args = (acc,last,original,ContextBuilder._format_step)
    for arm in ARMS:
        check = Supplements(selective=arm=="selective")
        need(check.plan(*args)==p[arm], "Frozen decision drift")
    acc.tools = ChargedNativeTools(ToolExecutor(reg),fixture.SETTINGS["tools"])
    acc.tools.calls = len(prefix)
    direct = Supplements()
    direct.after_native(*args)
    event = direct.events[-1]
    need(event["charged"] and len(ledger.entries)==acc.tools.calls==len(prefix)+1, "Accounting")
    need([e["step"] for e in ledger.entries]==[r["step_id"] for r in prefix]+[-i],"Original lost")
    after = ledger.gap_history.snapshot()
    prior, now, end = map(index,(before,after,s.final))
    final = {k for k,r in end.items() if r["status"]=="resolved"}
    closed = {(r["candidate"],tuple(r["scope"]),r["axis"]) for r in event["resolved"]}
    expected = {(r["candidate"],tuple(r["scope"]),r["axis"]) for r in p["selective"]["expected"]}
    decided = {k for k,r in now.items() if r["status"]=="resolved" and -i in r["refs"]
               and prior.get(k,{}).get("verdict") != r["verdict"]}
    need(closed <= decided, "Closure without receipt evidence")
    # Strong dependency evidence requires a formerly blocked proposition and
    # a new executable check sourced by this receipt. No implied future success.
    unlocked = {k for k,r in now.items() if r["status"]=="actionable"
                and prior.get(k,{}).get("status")=="blocked"
                and any(w["basis"]==-i for w in r["checks"])}
    # A same-scope split requires opposing observed verdicts on the same axis.
    split = any(any(other!=name and scope==sc and axis==ax and r["status"]=="resolved"
                    and r["verdict"]!=now[name,scope,axis]["verdict"]
                    for (other,sc,ax),r in now.items()) for name,scope,axis in decided)
    def native_key(r):
        return canonical(r["action_name"], r["action_input"] or {}, reg, s.ns)
    need(p["action"] not in {native_key(r) for r in prefix}, "Repeated tool")
    later = [native_key(r) for r in trajectory(s.steps[i:])]
    extra = vars(direct.steps[0]).copy()
    extra["step_id"] = i+1  # chronological adapter for the unmodified trajectory evaluator only
    packet = direct.render()
    msg = original.removesuffix(fixture.REMINDER)+packet+fixture.REMINDER
    p.update(digest=ledger.entries[-1]["observation_sha256"], closed=event["resolved"],
             old=old, new=bound(ledger), extra=extra,
             metrics=dict(extra=1, failed=int(event["reason"]!="observed"), resolved=len(closed),
                 reads_resolving=int(bool(closed)), no_change=int(not decided),
                 changed_BM=int(old!=bound(ledger)), split=int(split), unlock=int(bool(unlocked)),
                 later_same_tool=int(p["action"] in later),
                 later_same_verdict=int(bool(closed) and all(
                     k in final and end[k]["verdict"]==now[k]["verdict"] for k in closed)),
                 predicted_hit=int(bool(expected & closed)), chars=len(packet),
                 proxy_tokens=len(tok.encode_ordinary(msg))-len(tok.encode_ordinary(original))))


def grade(s):
    from evaluation import (agent_trajectory, evaluate_trajectory, load_ground_truth,
                            load_process_annotation, prediction_scores)
    folder = REPO/"process-label/boutique"/s.case[0]
    label = load_ground_truth(folder,s.case[1])
    ann = load_process_annotation(folder,s.case[1])
    def joint(names):
        for name in names:
            cause,sep,obj = name.partition("@")
            if sep and prediction_scores([dict(root_cause=cause,fault_object=obj)],label)["JRA"]:
                return True
        return False
    def auto(seq):
        ev = evaluate_trajectory(ann,agent_trajectory(dict(steps=seq)))
        return set(ev.established_ids)-set(ev.manual_review_milestones)
    s.correct = bool(prediction_scores(s.rec[3][:1],label)["JRA"])
    s.joint = joint(s.final_bm)
    for p in s.plans:
        seq = trajectory(s.steps[:p["native"]])
        base = auto(seq)
        after = auto(seq+[p["extra"]]) if not p["metrics"]["failed"] else base
        old,new = joint(p["old"]),joint(p["new"])
        p["metrics"].update(gain=int(new and not old),loss=int(old and not new),
                            gain_absent_final=int(new and not old and not s.joint),
                            extra_auto=len(after-base),lost_auto=len(base-after))


def summarize(group):
    totals = Counter(traces=len(group), cases=len({tuple(s.case) for s in group}))
    status = Counter()
    arms = {a:defaultdict(Counter) for a in ARMS}
    differences = []
    for s in group:
        totals.update(native=len(trajectory(s.steps)), correct_draft=int(s.correct),
                      final_joint=int(s.joint), omissions=len(s.omissions))
        status.update(s.status)
        choices = {}
        for arm in ARMS:
            selected = [p for p in s.plans if p[arm]["reason"]=="selected"]
            distinct = {}
            for p in selected:
                distinct.setdefault(p["action"],p)
            choices[arm] = distinct
            a = arms[arm]
            for k, rows in (("positions",selected),("distinct",distinct.values()),("first",selected[:1])):
                for p in rows:
                    a[k].update(p["metrics"])
            a["traces"].update(triggered=int(bool(selected)),silent=int(not selected),
                correct_triggered=int(bool(selected) and s.correct),
                incorrect_triggered=int(bool(selected) and not s.correct),
                gained=int(any(p["metrics"]["gain"] for p in distinct.values())),
                lost=int(any(p["metrics"]["loss"] for p in distinct.values())),
                covered_omissions=len(distinct.keys() & s.omissions))
        d,b = (choices[k] for k in ARMS)
        for action,p in d.items():
            q = b.get(action)
            if q and q["native"]==p["native"]:
                continue
            differences.append(dict(trace=s.trace, direct=p["native"], selective=q["native"] if q else None,
                correct_draft=s.correct, axes=sorted({t["axis"] for t in p["direct"]["targets"]}),
                changed_BM=p["metrics"]["changed_BM"], gain=p["metrics"]["gain"],
                loss=p["metrics"]["loss"], unlock=p["metrics"]["unlock"],
                later_same_verdict=p["metrics"]["later_same_verdict"]))
    return dict(totals=totals, status=status, arms=arms, differences=differences)


def main():
    tok = tiktoken.get_encoding("cl100k_base")
    need(signature(fixture.execute).parameters["selective_supplement"].default is False, "Default")
    refs = fixture.read(REPO/"research/rca_evidence/experiments/results/STATE_GUIDANCE.json")["traces"]
    sessions, hashes = [], []
    stats = defaultdict(Counter)
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            rules = rt.component.load_rules()
            for rec,ref in zip(records,refs,strict=True):
                sessions.append(freeze(rt,rules,rec,ref,root/str(ref["trace"]),stats,hashes))
            need(len(sessions)==139 and stats["totals"]["requests"]==909 and
                 sum(len(s.omissions) for s in sessions)==75, "Control population changed")
            need([sha(encode(col)) for col in zip(*hashes)]==[
                "8207bee352f5dc3b2682d0d807f69e9050f50bac39317a6e72fb03cfc46bda94",
                "db13972042563419d66b386988c257252264b45624198a6ff1ae466d9978d1d5"], "Pool drift")
            commitment = sha(encode([(s.trace,s.plans) for s in sessions]))
            for s in sessions:
                with fixture.metadata_canary(REPO/"benchmark/boutique"/s.case[0]/s.case[1]) as guard:
                    for p in s.plans:
                        fork(rt,rules,s,p,tok)
                need(not guard["label_read_attempts"], "Label used by tool")
                if s.strict:
                    for arm in ARMS:
                        check_sdk(s,arm)
        for s in sessions:
            grade(s)
        main_group = summarize([s for s in sessions if s.strict])
        other = summarize([s for s in sessions if not s.strict])
    print(encode(dict(commitment=commitment,strict=main_group,non_strict=other)))
    need(main_group["totals"]["traces"]==136 and
         main_group["arms"]["direct"]["first"]["reads_resolving"]==73, "First trigger drift")


if __name__ == "__main__":
    main()
