"""CDEA-03.3.3. Frozen native prefixes and isolated, single-read snapshot forks."""

from contextlib import nullcontext, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
import inheritance109 as prev
from inheritance109 import REPO, BASE, fixture, stage, engine, need, sha, encode
from fixed107 import PlacementLedger, registry
from combination108 import step
from opportunities98 import run
from competition110 import has, evidence, local, joint, inventory, plan, change, relations


def collect(rec, ref, path, tok, rt):
    saved = {}
    original = prev.inspect_position

    def monitor(acc, item):
        pos = original(acc, item)
        if pos.get("planned"):
            view = evidence(acc.ledger)
            choice = plan(acc.ledger, acc.registry, view, pos["eligible_tie"])
            need(len(choice["actions"]) == pos["direct_actions"], "Direct pool drift")
            if choice["probe"]:
                need(
                    len(choice["actions"]) == pos["candidates"] > 1
                    and pos["same_targets"]
                    and pos["all_equal"],
                    "Tie changed",
                )
            saved[id(pos)] = dict(step=pos["step"], view=view, **choice)
        return pos

    with patch.object(prev, "inspect_position", monitor):
        s, panels = prev.collect(rec, ref, path, tok, rt)
    if s.strict:
        s.ns = fixture.read(rec[0])["metadata"]["namespace"]
        s.plans = {arm: [saved[id(r)] for r in rows if r.get("planned")] for arm, rows in panels.items()}
    return s, panels


def replay(seq, s, rt, rules):
    ledger = PlacementLedger(s.ns, rt.component, rules)
    for item in seq:
        ledger.append(NS(prompt="", **item))
    return evidence(ledger)


def fork(s, arm, p, rt, rules):
    parent = p["step"]
    rows = s.arms[arm].obs
    cut = next(i + 1 for i, r in enumerate(rows) if r["step"] == parent)
    before = list(map(step, rows[:cut]))
    suffix = list(map(step, rows[cut:]))
    need(all(r["step_id"] != -parent for r in suffix), "Extra already attached")
    control = replay(before, s, rt, rules)
    need(control == p["view"], "Prefix mismatch")
    reg = registry(s.case)
    alternatives = []
    for action, goals in p["actions"]:
        need(all(yes and no and yes != no for _, _, _, yes, no in goals), "Incomplete forecast")
        with fixture.metadata_canary(REPO / "benchmark/boutique" / s.case[0] / s.case[1]) as guard:
            extra = run(action, reg, -parent)
        need(not guard["label_read_attempts"], "Label access")
        seq = before + [extra]
        alternatives.append(
            dict(
                error=bool(extra["error"]),
                receipt=sha(encode(extra)),
                extra=extra,
                now=replay(seq, s, rt, rules),
                end=replay(seq + suffix, s, rt, rules),
            )
        )
    return alternatives


def main():
    tok = tiktoken.get_encoding("cl100k_base")
    refs = fixture.read(BASE / "experiments/results/STATE_GUIDANCE.json")["traces"]
    with TemporaryDirectory() as tmp, redirect_stdout(StringIO()):
        root = Path(tmp)
        _, records = stage(root)
        with engine(REPO) as rt, patch("native_treatment.engine", lambda root: nullcontext(rt)):
            data = [
                collect(rec, ref, root / str(ref["trace"]), tok, rt)
                for rec, ref in zip(records, refs, strict=True)
            ]
            strict = [s for s, _ in data if s.strict]

            def seal():
                return sha(encode([(s.trace, s.plans) for s in strict]))

            frozen = seal()
            rules = rt.component.load_rules()
            for s in strict:
                s.end = replay(list(map(step, s.arms["direct"].obs)), s, rt, rules)
                s.trials = [
                    (arm, p, fork(s, arm, p, rt, rules))
                    for arm, plans in s.plans.items()
                    for p in plans
                    if p["probe"]
                ]
                # Probe an existing independent-state offer once per identical prefix.
                # These are NOT eligible tie actions, nor changes to the live v3 offer.
                s.checks = []
                shared = [[p for p in s.plans[arm] if p["shared_target"]] for arm in ("v3", "direct")]
                for left, right in zip(*shared, strict=True):
                    k = right["step"]

                    def prefix(arm):
                        seq = s.arms[arm].obs
                        return seq[: next(i + 1 for i, r in enumerate(seq) if r["step"] == k)]

                    need(
                        left == right and prefix("v3") == prefix("direct"),
                        "Separate corroboration controls required",
                    )
                    need(
                        right["corroborate"]
                        and not right["probe"]
                        and len(right["actions"]) == 1
                        and all(g[1] == "X" for g in right["actions"][0][1]),
                        "Different shared opportunity",
                    )
                    s.checks.append((right, fork(s, "direct", right, rt, rules)[0]))
            need(frozen == seal(), "Plans changed")
            outcomes = sha(encode([(s.trace, s.end, s.trials, s.checks) for s in strict]))
        need(
            encode(prev.report(data)) == encode(fixture.read(BASE / "experiments/results/INHERITANCE109.json")), "109 drift"
        )
        result = report(strict, frozen, outcomes)
    print(encode(result))


def coverage(view, correct):
    grounded = joint(view)
    good = {x for x in grounded if correct(x[1])}
    linked = joint(view, "BML")
    return dict(
        missing_mechanism=any(
            correct(n) and r["proof"]["M"]["verdict"] == "unknown" and has(r, "B")
            for (_, n), r in local(view).items()
        ),
        present=any(correct(r["name"]) for r in view),
        scoped=any(correct(name) for _, name in local(view)),
        bound=any(correct(name) for _, name in joint(view, "B")),
        correct=bool(good),
        wrong=bool(grounded - good),
        correct_link=bool(linked & good),
        wrong_link=bool(linked - good),
        correct_all=bool(joint(view, "BMLX") & good),
        correct_bounded=any(
            k == "bounded" and a in good and b not in good for k, a, b in relations(view)
        ),
        wrong_bounded=any(k == "bounded" and a not in good and b in good for k, a, b in relations(view)),
    )


def effects(a, b, ref, correct):
    old, new = joint(a), joint(b)
    return dict(
        **change(a, b, ref),
        new_correct=any(correct(n) for _, n in new - old),
        new_wrong=any(not correct(n) for _, n in new - old),
        lost_correct=any(correct(n) for _, n in old - new),
        new_correct_link=any(correct(n) for _, n in joint(b, "BML") - joint(a, "BML")),
        new_wrong_link=any(not correct(n) for _, n in joint(b, "BML") - joint(a, "BML")),
    )


def compare_auto(s, p, a, ann):
    from evaluation import agent_trajectory, evaluate_trajectory

    seq = list(map(step, s.arms["direct"].obs))
    cut = next(i + 1 for i, r in enumerate(seq) if r["step_id"] == p["step"])

    def auto(items):
        steps = [dict(r, step_id=i) for i, r in enumerate(items, 1)]
        ev = evaluate_trajectory(ann, agent_trajectory(dict(steps=steps)))
        return set(ev.established_ids) - set(ev.manual_review_milestones)

    base = auto(seq)
    changed = auto(seq[:cut] + [a["extra"]] + seq[cut:])
    return dict(auto_plus=len(changed - base), auto_minus=len(base - changed))


def score_trial(s, arm, p, alts, correct, ann):
    need(arm == "direct", "Separate end control required for another panel")
    old = p["view"]
    goals = [{(target, k) for target, k, *_ in wires} for _, wires in p["actions"]]
    need(all(x == goals[0] for x in goals), "Targets changed")
    targets = {t for t, k in goals[0]}
    need(len(targets) == 1, "Expected one shared target")
    (target,) = targets
    ref = -p["step"]
    base = local(old)[target]
    scope = target[0]
    branches = []
    for a in alts:
        r = local(a["now"]).get(target)
        branches.append(
            dict(
                failed=a["error"],
                **compare_auto(s, p, a, ann),
                reduced=bool(r and 0 < r["required"] < base["required"]),
                remaining=r["required"] if r else None,
                now=effects(old, a["now"], ref, correct),
                end=effects(s.end, a["end"], ref, correct),
            )
        )
    return dict(
        step=p["step"],
        control=coverage(old, correct),
        same_scope_bound=sum(k[0] == scope for k in joint(old, "B")),
        same_scope_joint=sum(k[0] == scope for k in joint(old)),
        target_correct=correct(target[1]),
        target_bound=has(base, "B"),
        target_unknown=[k for k, f in base["proof"].items() if f["verdict"] == "unknown"],
        axes=sorted(k for t, k in goals[0]),
        required=base["required"],
        branches=branches,
    )


def summarize(items, keys):
    # One item per position or branch, with IDs used only for grouping.
    return {
        key: dict(
            n=sum(bool(r[key]) for s, r in items),
            traces=len({s.trace for s, r in items if r[key]}),
            cases=len({tuple(s.case) for s, r in items if r[key]}),
        )
        for key in keys
    }


def report(strict, frozen, outcomes):
    from evaluation import load_ground_truth, prediction_scores, load_process_annotation

    prior = {r["trace"]: r for r in fixture.read(BASE / "experiments/results/COMBINATION108.json")["rows"]}
    fixed = {r["trace"]: r for r in fixture.read(BASE / "experiments/results/FIXED107.json")["rows"]}
    rows = []
    panels = {}
    for arm in ("v3", "direct"):
        items = [
            (
                s,
                dict(
                    inventory(p["view"]),
                    probe=p["probe"],
                    shared_target=p["shared_target"],
                    corroborate=p["corroborate"],
                    any_position=True,
                ),
            )
            for s in strict
            for p in s.plans[arm]
        ]
        panels[arm] = summarize(items, items[0][1])
    for s in strict:
        label = load_ground_truth(REPO / "process-label/boutique" / s.case[0], s.case[1])

        def correct(name):
            cause, sep, obj = name.partition("@")
            return bool(
                sep and prediction_scores([dict(root_cause=cause, fault_object=obj)], label)["JRA"]
            )

        history = prior[s.trace]
        ref = fixed[s.trace]
        draft = bool(prediction_scores(s.draft, label)["JRA"])
        need(draft == history["draft_correct"] == ref["draft_correct"], "Draft drift")
        end = dict(coverage(s.end, correct), **inventory(s.end))
        ann = load_process_annotation(REPO / "process-label/boutique" / s.case[0], s.case[1])
        trials = [score_trial(s, *trial, correct, ann) for trial in s.trials]
        checks = [
            dict(
                step=p["step"],
                failed=a["error"],
                **compare_auto(s, p, a, ann),
                now=effects(p["view"], a["now"], -p["step"], correct),
                end=effects(s.end, a["end"], -p["step"], correct),
            )
            for p, a in s.checks
        ]
        rows.append(
            dict(
                trace=s.trace,
                draft=draft,
                delayed=history["delayed"],
                only_wrong=bool(ref["direct"]["new_wrong"] and not ref["direct"]["joint"]),
                end=end,
                trials=trials,
                checks=checks,
            )
        )

    def subset(key):
        group = [(s, r) for s, r in zip(strict, rows, strict=True) if r[key]]
        return summarize(
            [(s, dict(r["end"], draft=r["draft"], all_traces=True)) for s, r in group],
            [*rows[0]["end"], "draft", "all_traces"],
        )

    trials = [(s, t) for s, r in zip(strict, rows, strict=True) for t in r["trials"]]
    branches = [(s, b) for s, t in trials for b in t["branches"]]
    summary = {k: summarize([(s, b[k]) for s, b in branches], branches[0][1][k]) for k in ("now", "end")}
    summary.update(
        summarize(
            [
                (
                    s,
                    dict(
                        failed=b["failed"],
                        reduced=b["reduced"],
                        reads=True,
                        auto_plus=b["auto_plus"],
                        auto_minus=b["auto_minus"],
                    ),
                )
                for s, b in branches
            ],
            ("reads", "failed", "reduced", "auto_plus", "auto_minus"),
        )
    )
    summary["positions"] = summarize(
        [
            (
                s,
                dict(
                    any_gain=any(b["now"]["new_correct"] for b in t["branches"]),
                    all_gain=all(b["now"]["new_correct"] for b in t["branches"]),
                    varying=len({encode(b) for b in t["branches"]}) > 1,
                    target_correct=t["target_correct"],
                ),
            )
            for s, t in trials
        ],
        ("any_gain", "all_gain", "varying", "target_correct"),
    )
    return dict(
        plans=frozen,
        outcomes=outcomes,
        panels=panels,
        summary=summary,
        groups={k: subset(k) for k in ("trials", "delayed", "only_wrong", "checks")},
        rows=rows,
    )


if __name__ == "__main__":
    main()
