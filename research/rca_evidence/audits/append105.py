"""Append-only recheck of CDEA-02 omissions. Never replace a native action.

Each branch stops after the added observations. Historical replies are never
reattached to a changed prefix. No model requests or automatic submissions.
"""
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
from replay_priority105 import (REPO, fixture, stage, engine, pair, need, sha, encode,
                                PlacementLedger, registry, canonical, run, trajectory)
from replay98 import bound
from cdea_lifecycle import OnlineGapHistory


def recheck(item, snapshot, key, key_of):
    """Same candidate, scope, predicate and still admissible canonical check."""
    original = {(t["candidate"], tuple(t["scope"]), t["axis"]) for t in item["targets"]}
    active = set()
    resolved = False
    for row in snapshot:
        target = (row["candidate"], tuple(row["scope"]), row["axis"])
        if target not in original:
            continue
        resolved |= row["status"] == "resolved"
        if row["status"] == "actionable" and any(key_of(w)==key for w in row["checks"]):
            active.add(target)
    return active, "already_resolved" if resolved else "no_current_check"


def branch(rt, rules, case, ns, prefix, items):
    reg = registry(case)
    ledger = PlacementLedger(ns, rt.component, rules)
    gaps = OnlineGapHistory()
    def add(s):
        ledger.append(NS(**dict({"prompt":""}, **s)))
        gaps.observe(ledger, reg)
    def key_of(w):
        return canonical(w["tool"],w["arguments"],reg,ns)
    original = [fixture.signature(s) for s in prefix]
    for s in prefix:
        add(s)
    old = bound(ledger)
    extended = list(prefix)
    events = Counter()
    with fixture.metadata_canary(REPO/"benchmark/boutique"/case[0]/case[1]) as guard:
        for _,item,_ in items:
            events["opportunities"] += 1
            key = key_of(item["checks"][0])
            need(key is not None, "Unsupported read")
            if any(canonical(s["action_name"],s["action_input"] or {},reg,ns)==key for s in extended):
                events["duplicate"] += 1
                continue
            active, reason = recheck(item,gaps.snapshot(),key,key_of)
            if not active:
                events[reason] += 1
                continue
            step = extended[-1]["step_id"]+1
            extra = run(key,reg,step)
            events["extra_reads"] += 1
            extended.append(extra)
            add(extra)
            if extra["error"]:
                events["failed"] += 1
                continue
            closed = set()
            for row in gaps.snapshot():
                target = row["candidate"],tuple(row["scope"]),row["axis"]
                if target in active and row["status"]=="resolved" and step in row["refs"]:
                    closed.add(row["axis"])
            events["resolved_by_new_read"] += int(bool(closed))
            for axis in closed:
                events["resolved_"+axis] += 1
    need(not guard["label_read_attempts"], "Label access")
    need([fixture.signature(s) for s in extended[:len(prefix)]]==original and
         len(extended)==len(original)+events["extra_reads"], "Native read changed")
    return case, prefix, extended, old, bound(ledger), events


def grade(samples):
    from evaluation import (agent_trajectory, evaluate_trajectory, load_ground_truth,
                            load_process_annotation, prediction_scores)
    counts = Counter(branches=len(samples), cases=len({tuple(x[0]) for x in samples}))
    for case, before, after, old, new, events in samples:
        folder = REPO/"process-label/boutique"/case[0]
        ann = load_process_annotation(folder,case[1])
        label = load_ground_truth(folder,case[1])
        def auto(seq):
            result = evaluate_trajectory(ann,agent_trajectory(dict(steps=seq)))
            return set(result.established_ids)-set(result.manual_review_milestones)
        def joint(candidates):
            for candidate in candidates:
                cause, sep, obj = candidate.partition("@")
                if sep and prediction_scores([dict(root_cause=cause,fault_object=obj)],label)["JRA"]:
                    return True
            return False
        a,b = auto(before),auto(after)
        counts.update(events)
        counts["native_reads"] += len(before)
        counts["total_reads"] += len(after)
        counts["added_milestone"] += int(bool(b-a))
        counts["lost_milestone"] += int(bool(a-b))
        counts["gained_correct_BM"] += int(not joint(old) and joint(new))
        counts["lost_correct_BM"] += int(joint(old) and not joint(new))
        counts["changed_BM_set"] += int(old!=new)
    return dict(counts)


def main():
    expected = fixture.read(REPO/"research/rca_evidence/experiments/results/STATE_GUIDANCE.json")["traces"]
    stats = {k:Counter() for k in ("totals","delivery","pool","reject","bindings","intersection",
                                   "multi_delivery","multi_binding","winners","sensitivity",
                                   "direct","missing_axes","unsupported_axes","direct_pairs")}
    original, diagnostics, cohort = [], [], []
    early, full = [], []
    with TemporaryDirectory() as d, redirect_stdout(StringIO()):
        root = Path(d)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root:nullcontext(rt)):
            for rec, ref in zip(records,expected,strict=True):
                frames, planned, missed = pair(rec,ref,root/str(ref["trace"]),stats)
                diagnostics.append(sha(encode([f.pop("diagnostic") for f in frames])))
                original.append(sha(encode(frames)))
                if missed:
                    cohort.append((*planned[:3], missed))
            need(sha(encode(diagnostics))=="8207bee352f5dc3b2682d0d807f69e9050f50bac39317a6e72fb03cfc46bda94"
                 and sha(encode(original))=="db13972042563419d66b386988c257252264b45624198a6ff1ae466d9978d1d5",
                 "Action pool drift")
            need(len(cohort)==73 and sum(len(r[-1]) for r in cohort)==75, "Cohort drift")
            rules = rt.component.load_rules()
            for case, ns, steps, missed in cohort:
                full.append(branch(rt,rules,case,ns,trajectory(steps),missed))
                for item in missed:
                    i = item[0]-1
                    later = trajectory(steps[i:])
                    if later:
                        early.append(branch(rt,rules,case,ns,trajectory(steps[:i])+later[:1],[item]))
        need(len(early)==71, "Unexpected number of subsequent native reads")
        results = dict(after_next=grade(early),after_history=grade(full))
    print(encode(results))


if __name__ == "__main__":
    main()
