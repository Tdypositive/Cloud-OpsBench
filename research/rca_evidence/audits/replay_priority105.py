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
from replay99 import PlacementLedger, REPO, stage, engine, need, fixture, v3, registry, canonical, run, trajectory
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
    swaps, comparisons, missing = [], [], {}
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
        diag = f["diagnostic"]
        scoped = diag["rows"]
        current = {key(r["check"]) for r in integrated}
        allowed = {tuple(r["key"]) for r in scoped}
        need(allowed <= actions, "Action added to independent inventory")
        match = allowed & current
        if scoped:
            stats["direct"]["with_checks"] += 1
            if match:
                stats["direct"]["in_integrated"] += 1
            elif current:
                stats["direct"]["only_different_integrated"] += 1
            else:
                stats["direct"]["no_integrated_check"] += 1
            stats["direct"]["missing_from_main_pool"] += int(not (allowed & keys))
            stats["direct"]["already_shown"] += int(any(
                (old["packet"] or {}).get("check") and key(old["packet"]["check"]) in allowed
                for old in advice[:i-1]))
            next_key = (canonical(after[i]["action_name"],after[i]["action_input"] or {},reg,ns)
                        if after[i]["action_type"]=="tool" else None)
            next_matches = next_key is not None and next_key in {
                canonical(w["tool"],w["arguments"],reg,ns) for d in scoped for w in d["checks"]}
            stats["direct"]["same_as_next_tool"] += int(next_matches)
            stats["direct"]["same_as_next_tool_when_absent"] += int(next_matches and not match)
            if not match:
                if exact:
                    for d in scoped:
                        missing.setdefault(tuple(d["key"]), (i+1, d, event["reason"]))
                stats["missing_axes"]["".join(sorted({t["axis"] for d in scoped for t in d["targets"]}))] += 1
                flags = set()
                for d in scoped:
                    for t in d["targets"]:
                        pair = t["candidate"],tuple(t["scope"])
                        flags.add("".join(k for k in "BM" if state[pair+(k,)]["verdict"]!="supported") or "both_supported")
                stats["unsupported_axes"]["+".join(sorted(flags))] += 1
        if len(scoped)>1:
            stats["direct"]["multiple"] += 1
            stats["direct"]["top_set_changes"] += int(diag["dynamic"]!=diag["five"])
            stats["direct"]["dynamic_tie"] += int(len(diag["dynamic"])>1)
            if exact:
                stats["direct"]["strict_multiple"] += 1
                # Read all alternatives from the same prefix. The first is
                # only a reference for pairwise measurement, not a v3 winner.
                for j in range(1,len(scoped)):
                    event = dict(reference_wins=[p for p in ("five","dynamic") if diag[p]==[0]],
                                 other_wins=[p for p in ("five","dynamic") if diag[p]==[j]])
                    comparisons.append((i+1,scoped[0]["checks"][0],scoped[j]["checks"][0],event))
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
    return frames, (record[1],ns,after,swaps,comparisons), list(missing.values())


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


def check_missing(rt, rules, case, ns, steps, missed):
    """First absent position per strict trajectory and canonical action.

    Make one independent read and replay only the original prefix. Never
    reattach subsequent historical replies to the changed observation.
    """
    reg = registry(case)
    results = []
    def action(s):
        return canonical(s["action_name"],s["action_input"] or {},reg,ns)
    with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
        for request,item,reason in missed:
            before = trajectory(steps[:request-1])
            later = trajectory(steps[request-1:])
            wire = item["checks"][0]
            key = canonical(wire["tool"],wire["arguments"],reg,ns)
            need(key and all(action(s)!=key for s in before), "Not a novel probe")
            readout = run(key,reg,request)
            ledger = PlacementLedger(ns,rt.component,rules)
            for step in before:
                ledger.append(NS(**step))
            def verified(t):
                name, axis = t["candidate"], t["axis"]
                q = ledger.state["Q"].get(name,{})
                if q.get("scope") != t["scope"]:
                    return None
                return q["conditions"][axis]
            need(all((verified(t) or {}).get("verdict")=="unknown" for t in item["targets"]),
                 "Expected an unresolved scoped proposition")
            event = dict(later=any(action(s)==key for s in later), silent=reason=="no_admissible_check",
                         supported=False, refuted=False, binding=False, mechanism=False)
            if not readout["error"]:
                ledger.append(NS(prompt="", **readout))
                for t in item["targets"]:
                    finding = verified(t) or {}
                    v = finding.get("verdict")
                    if v=="supported" and request in finding["positive"]:
                        event["supported"] = True
                        event["binding"] |= t["axis"]=="B"
                        event["mechanism"] |= t["axis"]=="M"
                    if v=="refuted" and request in finding["negative"]:
                        event["refuted"] = True
            results.append((event,before,later,readout,None))
    need(not guard["label_read_attempts"], "Lookup used labels")
    return results


def main():
    expected = fixture.read(REPO/"research/rca_evidence/experiments/results/STATE_GUIDANCE.json")["traces"]
    stats = {k:Counter() for k in ("totals","delivery","pool","reject","bindings","intersection",
                                   "multi_delivery","multi_binding","winners","sensitivity",
                                   "direct","missing_axes","unsupported_axes","direct_pairs")}
    sessions, fingerprints, scoped_hashes, omissions = [], [], [], []
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine",lambda root:nullcontext(rt)):
            for rec, ref in zip(records,expected,strict=True):
                frames, planned, missed = pair(rec,ref,root/str(ref["trace"]),stats)
                scoped_hashes.append(sha(encode([f.pop("diagnostic") for f in frames])))
                fingerprints.append(sha(encode(frames)))
                sessions.append(planned)
                if missed:
                    omissions.append((ref,planned[:3],missed))
            need(sha(encode(scoped_hashes))=="8207bee352f5dc3b2682d0d807f69e9050f50bac39317a6e72fb03cfc46bda94"
                 and sha(encode(fingerprints))=="db13972042563419d66b386988c257252264b45624198a6ff1ae466d9978d1d5",
                 "Recheck frozen action sets before probing")
            rules = rt.component.load_rules()
            samples = [(ref,args[0],check_missing(rt,rules,*args,missed))
                       for ref,args,missed in omissions]
        frozen = sha(encode(fingerprints))
        need(frozen=="db13972042563419d66b386988c257252264b45624198a6ff1ae466d9978d1d5",
             "The primary comparison has changed")
        direct_digest = sha(encode(scoped_hashes))
        observations = [(case,probe(case,ns,seq,swaps)) for case,ns,seq,swaps,_ in sessions if swaps]
        additional = [(case,probe(case,ns,seq,pairs)) for case,ns,seq,_,pairs in sessions if pairs]
        # Only now load official annotations. No changed action goes back into replay.
        note = stats["omissions"] = Counter()
        note["cases"] = len({tuple(case) for _,case,_ in samples})
        note["trajectories"] = len(samples)
        for ref,case,rows in samples:
            for entry in measure(case,rows):
                note["checks"] += 1
                for name in ("valid","later","silent","binding","mechanism","refuted"):
                    note[name] += int(entry[name])
                determined = entry["supported"] or entry["refuted"]
                note["resolved"] += int(determined)
                note["resolved_not_read_later"] += int(determined and not entry["later"])
                note["resolved_after_silent"] += int(determined and entry["silent"])
                note["original_correct"] += int(ref["correct"])
                if entry["valid"]:
                    note["new_milestone"] += int(entry["gain"]>0)
                    note["novel_over_trace"] += int(entry["novel"]>0)
                    if entry["equal_tools"]:
                        note["has_next_read"] += 1
                        note["extra_vs_next"] += int(entry["extra"]>0)
                        note["loss_vs_next"] += int(entry["lost"]>0)
                        note["loss_on_correct"] += int(entry["lost"]>0 and ref["correct"])
        stats["direct_pairs"]["cases"] = len({tuple(case) for case,_ in additional})
        for case,rows in additional:
            for entry in measure(case,rows):
                counts = stats["direct_pairs"]
                counts["pairs"] += 1
                if "vs_offer_extra" not in entry:
                    counts["invalid"] += 1
                    continue
                extra, lost = entry["vs_offer_extra"], entry["vs_offer_lost"]
                counts["different_milestones"] += int(extra+lost>0)
                for policy in ("five","dynamic"):
                    if policy in entry["wins"]["reference_wins"]:
                        counts[policy+"_extra_"+str(lost)+"_lost_"+str(extra)] += 1
                    elif policy in entry["wins"]["other_wins"]:
                        counts[policy+"_extra_"+str(extra)+"_lost_"+str(lost)] += 1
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
    print(encode(dict(stats, frozen=frozen, direct_digest=direct_digest)))


if __name__ == "__main__":
    main()
