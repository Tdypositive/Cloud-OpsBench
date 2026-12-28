"""Paired native replay. Freeze all pools before independent one-read swaps."""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from functools import partial
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
from replay99 import REPO, stage, engine, need, fixture, v3, registry, canonical, run, trajectory
from replay101 import measure
from survey101 import sha, encode
from cdea_actions import validated_arguments
from cdea_gap_guidance import identity


def replay(record, folder, active):
    version = NS(POLICY=v3.ADDRESS_POLICY, verify=partial(v3.verify, address=True))
    wrapped = partial(fixture.execute, address_guidance=True, gap_lifecycle=True,
                      compare_priorities=active)
    with patch.object(fixture, "new", version), patch.object(fixture, "execute", wrapped):
        return fixture.replay(record, folder, True)


def pair(record, ref, folder, stats):
    off, on = folder/"off", folder/"on"
    baseline, before = replay(record, off, False)
    trial, after = replay(record, on, True)
    need(not (off/"priority_comparison.json").exists(), "Off side effect")
    need(trial == baseline, "Execution drift")
    for name in ("ledger", "advice", "observations", "reviews", "gap_history"):
        need(fixture.read(off/(name+".json")) == fixture.read(on/(name+".json")), name)
    for a, b, saved in zip(before, after, ref["rows"], strict=True):
        need(a["prompt"] == b["prompt"] and sha(a["prompt"]) == saved["a"], "Input drift")
        need(fixture.signature(a) == fixture.signature(b)
             and a["raw_model_output"] == b["raw_model_output"], "Action drift")
    exact = record[-1]=="exact_receipt" and not trial["drift"] and not any(
        s.get("error") for s in trajectory(after))
    need(exact == ref["exact"], "Cohort drift")
    advice = fixture.read(on/"advice.json")
    frames = fixture.read(on/"priority_comparison.json")
    by_step = {frame["step"]:frame for frame in frames}
    history = fixture.read(on/"gap_history.json")["frames"]
    receipts = {frame["step"]:frame for frame in history}
    expected = {i for i,f in receipts.items() if f["receipt"]=="observed"}
    need(len(frames)==len(by_step) and set(by_step)==expected, "Planner count drift")
    totals = stats["totals"]
    totals["traces"] += 1
    totals["strict_traces"] += int(exact)
    totals["requests"] += len(after)
    totals["planned"] += len(frames)
    totals["strict_requests"] += len(after)*int(exact)
    state = {}
    ns = fixture.read(record[0])["metadata"]["namespace"]
    reg = registry(record[1])
    def key(check):
        name = check["tool"]
        return identity(name, validated_arguments(name,check["arguments"],reg,ns))
    swaps = []
    for i,event in enumerate(advice,1):
        need(event["request"] == i+1, "Request drift")
        if i in receipts:
            for r in receipts[i]["changes"]:
                state[r["candidate"], tuple(r["scope"]), r["axis"]] = r
        actions = {key(w) for r in state.values() if r["status"]=="actionable" for w in r["checks"]}
        totals["with_actions"] += int(bool(actions))
        totals["multiple_tracked_actions"] += int(len(actions)>1)
        stats["delivery"][event["reason"]] += 1
        if i not in by_step:
            continue
        f = by_step[i]
        pool = f["pool"]
        keys = {tuple(r["key"]) for r in pool}
        need(len(keys)==len(pool) and all(tuple(r["key"])==key(r["check"]) for r in pool),
             "Duplicate or unnormalized action")
        need(all(r["check"]["basis"] in r["refs"] and max(r["refs"])<=i for r in pool),
             "Invalid provenance")
        stats["pool"][f["reason"]] += 1
        stats["reject"].update(r["reason"] for r in f["rejected"])
        stats["bindings"].update(r["binding"] for r in pool)
        stats["intersection"][str((bool(actions),bool(keys),bool(actions & keys)))] += 1
        integrated = [r for r in event["frontier"] if r.get("check")]
        totals["integrated_single"] += int(len(integrated)==1)
        totals["integrated_multiple"] += int(len(integrated)>1)
        totals["fallback_single"] += int(not pool and len(integrated)==1)
        totals["delivered_check"] += int(event["reason"]=="offer" and bool(event["packet"].get("check")))
        if len(pool)<2:
            continue
        totals["multi"] += 1
        totals["strict_multi"] += int(exact)
        stats["multi_delivery"][event["reason"]] += 1
        stats["multi_binding"].update(r["binding"] for r in pool)
        for policy in ("v3","five","dynamic"):
            stats["winners"][policy+"_"+str(len(f[policy]))] += 1
        if f["reason"]!="comparable":
            need(f["five"]==f["dynamic"]==f["v3"],"Unsafe partial comparison")
        if f["five"]!=f["v3"] or f["dynamic"]!=f["v3"]:
            totals["changed_top_set"] += 1
        if not exact or event["reason"]!="offer" or len(f["v3"])!=1:
            continue
        original = f["v3"][0]
        need(pool[original]["check"]==event["packet"]["check"], "Baseline mismatch")
        # Every other choice is a sensitivity probe, even when neither policy chooses it.
        for j,r in enumerate(pool):
            if j==original:
                continue
            wins = [p for p in ("five","dynamic") if f[p]==[j]]
            swaps.append((i+1,pool[original]["check"],r["check"],wins))
    return frames, [(record[1],ns,after,swaps)] if swaps else []


def probe(case,ns,steps,swaps):
    reg = registry(case)
    def read(wire,i):
        k = canonical(wire["tool"],wire["arguments"],reg,ns)
        need(k is not None,"Probe outside finite action set")
        return run(k,reg,i)
    rows = []
    with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
        for i,base,other,wins in swaps:
            rows.append((dict(wins=wins),trajectory(steps[:i-1]),trajectory(steps[i-1:]),
                         read(other,i),read(base,i)))
    need(not guard["label_read_attempts"], "Lookup used labels")
    return rows


def main():
    expected = fixture.read(REPO/"research/rca_evidence/STATE_GUIDANCE.json")["traces"]
    stats = {k:Counter() for k in ("totals","delivery","pool","reject","bindings","intersection",
                                   "multi_delivery","multi_binding","winners","sensitivity")}
    sessions, fingerprints = [], []
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            for rec, ref in zip(records,expected,strict=True):
                frames, planned = pair(rec,ref,root/str(ref["trace"]),stats)
                fingerprints.append(sha(encode(frames)))
                sessions.extend(planned)
        frozen = sha(encode(fingerprints))
        observations = [(case,probe(case,ns,seq,swaps)) for case,ns,seq,swaps in sessions]
        # Only now load official annotations. No changed action goes back into replay.
        stats["sensitivity"]["cases"] = len({tuple(case) for case,_ in observations})
        for case,rows in observations:
            for entry in measure(case,rows):
                counts = stats["sensitivity"]
                counts["swaps"] += 1
                counts["selected_by_alternative"] += int(bool(entry["wins"]))
                if "vs_offer_extra" not in entry:
                    counts["invalid_pair"] += 1
                else:
                    counts["extra_"+str(entry["vs_offer_extra"])+"_lost_"+str(entry["vs_offer_lost"])] += 1
    need(stats["totals"]["traces"]==139 and stats["totals"]["requests"]==909, "Archive drift")
    print(encode(dict(stats, frozen=frozen)))


if __name__ == "__main__":
    main()
