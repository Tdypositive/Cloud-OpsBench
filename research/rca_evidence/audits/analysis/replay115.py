"""Independent one-read probes. No live model, no edits to any stored trajectory."""
from collections import Counter, defaultdict
from contextlib import nullcontext, redirect_stdout
from dataclasses import asdict
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
import generation114 as audit
from inheritance109 import BASE, REPO, engine, fixture, stage, encode, sha, need
from replay98 import bound, registry, PlacementLedger
from opportunities98 import run
from cdea_supplement import canonical
from cdea_candidate_sets import usable_refs
from proposals115 import generate, identity, verdict


def collect(rec, ref, path, tok, rt):
    plans = {}
    original = audit.base.inspect_position

    def monitor(acc, last):
        row = original(acc, last)
        i = last.step_id
        # The v3 replay is first. Only keep its planning positions.
        if row.get("planned") and i not in plans:
            old = audit.capture(acc)
            keys = {k for k, _ in old["main"] + old["direct"]}
            if old["offer"]:
                keys.add(old["offer"][0])
            ledger = acc.ledger
            offers, rejected = generate(ledger, acc.registry, canonical, usable_refs(ledger),
                                        ledger.gap_history.snapshot())
            plans[i] = dict(g0=sorted(keys - {None}), g1=[asdict(x) for x in offers],
                            rejected=dict(rejected))
        return row

    with patch.object(audit.base, "inspect_position", monitor):
        sample, panels = audit.base.collect(rec, ref, path, tok, rt)
    if sample.strict:
        indices = [r["step"] for r in panels["v3"] if r.get("planned")]
        sample.plans = {i: plans[i] for i in indices}
        sample.ns = fixture.read(rec[0])["metadata"]["namespace"]
    return sample


def step(r):
    return dict(step_id=r["step"], action_type="tool", action_name=r["tool"],
                action_input=r["arguments"], observation=r["observation"], error=r["error"])


def pools(plan):
    a = set(plan["g0"])
    b = {p["action"] for p in plan["g1"]}
    return {"G0": a, "G1": b, "union": a | b, "added": b - a}


def views(seq, rt, rules, ns):
    ledger = PlacementLedger(ns, rt.component, rules)
    for item in seq:
        ledger.append(NS(prompt="", **item))
    opposition = set()
    states = {}
    for c, info in ledger.evaluated:
        scope = tuple(info.get("competition_scope_key") or ())
        if not scope or info.get("candidate_source") != "observed":
            continue
        for axis in "BMLX":
            value = info["conditions"].get(axis, {}).get("verdict")
            if value in ("supported", "refuted"):
                states[c.identity, scope, axis] = value
    for (c, scope, axis), value in states.items():
        if any(k != c and s == scope and a == axis and v != value
               for (k, s, a), v in states.items()):
            opposition.add((c, scope, axis))
    return set(bound(ledger)), opposition


def probe(s, rt, rules):
    reg = registry(s.case)
    seq = [step(r) for r in s.arms["v3"].obs]
    actions = [canonical(r["action_name"], r["action_input"], reg, s.ns) for r in seq]
    baseline = views(seq, rt, rules, s.ns)
    outcomes = []
    with fixture.metadata_canary(REPO/"benchmark/boutique"/s.case[0]/s.case[1]) as guard:
        for i, item in enumerate(seq):
            parent = item["step_id"]
            if parent not in s.plans:
                continue
            plan = s.plans[parent]
            arms = pools(plan)
            before = views(seq[:i+1], rt, rules, s.ns)
            for key in sorted(arms["union"]):
                need(key not in actions[:i+1], "Attempted action in pool")
                extra = run(key, reg, -parent)
                args, raw = extra["action_input"], extra["observation"]
                offers = [p for p in plan["g1"] if p["action"] == key]
                mismatch = bool(offers and not extra["error"] and not identity(
                    raw, args["resource_type"], args["name"], s.ns))
                if mismatch:
                    extra["error"] = "identity mismatch"
                observed = not extra["error"]
                now = views(seq[:i+1] + [extra], rt, rules, s.ns) if observed else before
                end = views(seq[:i+1] + [extra] + seq[i+1:], rt, rules, s.ns) if observed else baseline
                outcomes.append(dict(index=i, key=key, arms=[k for k,v in arms.items() if key in v],
                    extra=extra, observed=observed, mismatch=mismatch, offers=offers,
                    questions=sorted({p["question"] for p in offers}),
                    tested=observed and any(verdict(raw, p["question"]) != "unknown" for p in offers),
                    later=key in actions[i+1:], immediate=key in actions[i+1:i+2],
                    added_now=now[0]-before[0], split=bool(now[1]-before[1]),
                    added_end=end[0]-baseline[0], base_end=baseline[0], lost_end=baseline[0]-end[0]))
    need(not guard["label_read_attempts"], "Label read in snapshot probe")
    return seq, actions, outcomes


def score(s, frozen):
    from evaluation import (agent_trajectory, evaluate_trajectory, load_ground_truth,
                            load_process_annotation, prediction_scores)
    folder = REPO/"process-label/boutique"/s.case[0]
    label = load_ground_truth(folder, s.case[1])
    ann = load_process_annotation(folder, s.case[1])
    seq, actions, outcomes = frozen

    def correct(name):
        cause, sep, obj = name.partition("@")
        return bool(sep and prediction_scores([dict(root_cause=cause, fault_object=obj)], label)["JRA"])

    def auto(steps):
        rows = [dict(x, step_id=n) for n, x in enumerate(steps, 1)]
        result = evaluate_trajectory(ann, agent_trajectory(dict(steps=rows)))
        return set(result.established_ids) - set(result.manual_review_milestones)

    historical = auto(seq)
    arms = defaultdict(Counter)
    questions = defaultdict(Counter)
    baseline_keys = {k for plan in s.plans.values() for k in plan["g0"]}
    seen = defaultdict(set)
    rejected = Counter()
    for plan in s.plans.values():
        rejected.update(plan["rejected"])
        for arm, keys in pools(plan).items():
            arms[arm].update(positions=int(bool(keys)), multi=int(len(keys)>1), candidates=len(keys))
    available = set()
    for i, key in enumerate(actions):
        if i and key and key not in available and seq[i-1]["step_id"] in s.plans:
            for arm, keys in pools(s.plans[seq[i-1]["step_id"]]).items():
                arms[arm].update(comparable=1, covered=int(key in keys))
        available.add(key)

    for r in outcomes:
        i = r["index"]
        seq1 = seq[:i+1] + [r["extra"]] + seq[i+1:]
        gain = bool(r["observed"] and auto(seq1) - historical)
        joint = any(map(correct, r["added_end"])) and not any(map(correct, r["base_end"]))
        other = any(not correct(x) for x in r["added_end"])
        flags = dict(probes=1, never_g0=r["key"] not in baseline_keys,
                     novel_milestone=gain and not r["later"] and r["key"] not in baseline_keys,
                     novel_joint=joint and not r["later"] and r["key"] not in baseline_keys,
                     observed=r["observed"], scope_mismatch=r["mismatch"],
                     local_verdict=r["tested"], explicit_target=any(x["targets"] for x in r["offers"]),
                     immediate=r["immediate"], later=r["later"], absent=not r["later"],
                     milestone=gain, absent_milestone=gain and not r["later"],
                     split=r["split"], now_correct_bm=any(map(correct,r["added_now"])),
                     end_gain=joint, end_nonlabel=other, mixed=joint and other,
                     end_loss=any(map(correct,r["lost_end"])))
        for arm in r["arms"]:
            if r["key"] in seen[arm]:
                continue
            seen[arm].add(r["key"])
            arms[arm].update({k:int(v) for k,v in flags.items()})
            if arm == "added":
                for q in r["questions"]:
                    questions[q].update({k:int(v) for k,v in flags.items()})
    return dict(trace=s.trace, draft=bool(prediction_scores(s.draft, label)["JRA"]),
                arms=arms, added_questions=questions, rejected=rejected)


def main():
    tok = tiktoken.get_encoding("cl100k_base")
    refs = fixture.read(BASE/"experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            data = [collect(rec, ref, root/str(ref["trace"]), tok, rt)
                    for rec, ref in zip(records, refs, strict=True)]
            strict = [s for s in data if s.strict]
            def seal():
                return sha(encode([(s.trace, s.plans) for s in strict]))
            digest = seal()
            need(len(strict)==136 and len({tuple(s.case) for s in strict})==95 and
                 sum(len(s.plans) for s in strict)==569, "Panel drift")
            rules = rt.component.load_rules()
            frozen = [probe(s, rt, rules) for s in strict]
        need(digest == seal(), "Proposals changed during probing")
        rows = [score(s, f) for s,f in zip(strict, frozen, strict=True)]
        def aggregate(sub):
            total = defaultdict(Counter)
            groups = defaultdict(Counter)
            cases = defaultdict(set)
            for s,r in zip(strict, rows, strict=True):
                if sub and r["draft"]:
                    continue
                for arm, stats in r["arms"].items():
                    total[arm].update(stats)
                    for k,v in stats.items():
                        if v:
                            cases[arm,k].add(tuple(s.case))
                for q, stats in r["added_questions"].items():
                    groups[q].update(stats)
            return dict(arms=total, added_questions=groups,
                        cases={a:{k:len(cases[a,k]) for k in total[a]} for a in total})
        full = aggregate(False)
        need(full["arms"]["G0"]["covered"]==23 and full["arms"]["G0"]["comparable"]==434,
             "Baseline coverage drift")
        previous = {r["trace"]: r for r in fixture.read(
            BASE/"experiments/results/GENERATION114.json")["rows"]}
        for row in rows:
            prior = previous[row["trace"]]
            stats, ref = row["arms"]["G0"], prior["counts"]
            need(row["draft"] == prior["draft"] and
                 stats["covered"] == ref.get("covered", 0) and
                 stats["comparable"] == ref.get("outside", 0) + ref.get("covered", 0),
                 "Per-trace baseline drift")
        result = dict(seal=digest, full=full, wrong=aggregate(True), rows=rows)
    print(encode(result))


if __name__ == "__main__":
    main()
