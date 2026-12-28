"""CDEA-03.3.5: rank frozen native and supplemental pools separately, offline."""

from collections import Counter
from contextlib import nullcontext, redirect_stdout
from io import StringIO
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import block_models88  # noqa: F401
import tiktoken
import discrimination110 as previous
import inheritance109 as replay
from inheritance109 import REPO, BASE, fixture, stage, engine, need, sha, encode
import cdea_gap_guidance as gap
from cdea_priority import Target, compare, direct_pool
from cdea_supplement import canonical, choose
from cdea_actions import select_check
from cdea_candidate_sets import usable_refs


def winner(top):
    return top[0] if len(top) == 1 else None


def decisions(rows, state, native):
    """Compare the existing scores. The supplemental baseline admits only singletons."""
    pool = [
        dict(priority=r.get("priority", []), targets=[Target(**t) for t in r["targets"]]) for r in rows
    ]
    result = compare(pool, state)
    ambiguous = (
        len(
            {tuple(r["scope"]) for r in rows}
            if native
            else {tuple(t["scope"]) for r in rows for t in r["targets"]}
        )
        > 1
    )
    base = result["v3"] if native else list(range(len(rows)))
    # No implicit preference for an unbound service or across unrelated objects.
    comparable = result["reason"] == "comparable" and not ambiguous
    tops = [base] + [result[k] if comparable else base for k in ("five", "dynamic")]
    return dict(
        tops=[sorted(rows[i]["key"] for i in top) for top in tops],
        comparable=comparable,
        cross=ambiguous,
        incomplete=result["reason"] == "incomplete_binding",
    )


def check_invariance(rows, state, native):
    """Bijections on opaque action keys, candidates and scopes after admission."""
    base = decisions(rows, state, native)
    if len(rows) < 2:
        return base
    names = sorted(
        {r["candidate"] for r in state}
        | {t[k] for r in rows for t in r["targets"] for k in ("candidate", "rival") if t.get(k)}
    )
    scopes = sorted(
        {tuple(r["scope"]) for r in state}
        | {tuple(r["scope"]) for r in rows if "scope" in r}
        | {tuple(t["scope"]) for r in rows for t in r["targets"]}
    )
    rename = {v: "h" + str(i) for i, v in enumerate(reversed(names))}
    domain = {v: ("scope", str(i)) for i, v in enumerate(reversed(scopes))}
    keys = {r["key"]: ("check", str(i)) for i, r in enumerate(reversed(rows))}
    need(len(keys) == len(rows), "Duplicate action")

    def transform(t):
        extra = dict(rival=rename[t["rival"]]) if t.get("rival") else {}
        return dict(t, candidate=rename[t["candidate"]], scope=domain[tuple(t["scope"])], **extra)

    renamed = [
        dict(
            r,
            key=keys[r["key"]],
            targets=[transform(t) for t in reversed(r["targets"])],
            **(dict(scope=domain[tuple(r["scope"])]) if native else {}),
        )
        for r in rows
    ]
    expected = dict(base, tops=[sorted(keys[k] for k in top) for top in base["tops"]])
    need(len(rows) <= 6, "Review permutation workload")
    altered = [transform(t) for t in reversed(state)]
    for order in permutations(range(len(rows))):
        need(decisions([rows[i] for i in order], state, native) == base, "Order affected rank")
        need(
            decisions([renamed[i] for i in order], altered, native) == expected, "Identity affected rank"
        )
    return base


def metrics(result, size):
    base, five, dynamic = result["tops"]
    return dict(
        multi=size > 1,
        comparable=result["comparable"],
        cross=result["cross"],
        incomplete=result["incomplete"],
        base_unique=len(base) == 1,
        base_tie=len(base) > 1,
        base_silent=winner(base) is None,
        five_set=base != five,
        dynamic_set=base != dynamic,
        rank_set=five != dynamic,
        five_pick=winner(base) != winner(five),
        dynamic_pick=winner(base) != winner(dynamic),
        rank_pick=winner(five) != winner(dynamic),
        dynamic_tie=len(dynamic) > 1,
        dynamic_unique=len(dynamic) == 1,
        dynamic_silent=winner(dynamic) is None,
    )


def capture(acc, position, generated):
    ledger, reg = acc.ledger, acc.registry
    audit = ledger.priority_audit
    frame = audit.frame
    state = audit.snapshot
    need(state == ledger.gap_history.snapshot(), "Stale state")

    def key(w):
        return canonical(w["tool"], w["arguments"], reg, ledger.namespace)

    main = frame["pool"]
    integrated = [key(r["check"]) for r in acc.records[-1]["frontier"] if r.get("check")]
    m = check_invariance(main, state, True)
    need(m["tops"][0] == sorted(main[i]["key"] for i in frame.get("v3", [])), "v3 drift")
    if m["comparable"]:
        for i, k in enumerate(("five", "dynamic"), 1):
            need(m["tops"][i] == sorted(main[j]["key"] for j in frame[k]), "Native rank drift")
    rejected = Counter(r["reason"] for r in frame["rejected"])
    need(
        not (rejected["ambiguous_scope"] or rejected["inconsistent_check"]),
        "Group rejection needs recount",
    )
    merged = generated - len(frame["rejected"]) - len(main)
    need(merged >= 0, "Native proposal mismatch")
    valid = usable_refs(ledger)
    prior = {key(dict(tool=e["tool"], arguments=e["args"])) for e in ledger.entries}
    counts = Counter()

    def admitted(w):
        counts["bindings"] += 1
        k = key(w)
        if k and k not in prior and w["basis"] in valid and select_check([w], ledger, reg)[0] == w:
            counts["admitted"] += 1
            return k

    pool = direct_pool(state, admitted, prior)
    rows = pool["rows"]
    d = check_invariance(rows, state, False)
    if d["comparable"]:
        for i, k in enumerate(("five", "dynamic"), 1):
            need(d["tops"][i] == sorted(rows[j]["key"] for j in pool[k]), "Supplement rank drift")
    permit = bool(position["eligible"] and not pool["excluded_scopes"] and not d["cross"])
    chosen, reason = choose(ledger, reg)
    if permit:
        need((chosen["key"] if chosen else None) == winner(d["tops"][0]), "Supplement control drift")
    main_keys = {key(r["check"]) for r in main}
    extras = {r["key"] for r in rows}
    need(None not in extras, "Unusable action")
    multi = len(rows) > 1
    goals = {
        encode(
            sorted(
                [
                    (t["candidate"], tuple(t["scope"]), t["axis"], w["supports"], w["challenges"])
                    for t, w in zip(r["targets"], r["checks"], strict=True)
                ]
            )
        )
        for r in rows
    }
    stats = dict(
        ungated_multi_same_unique=multi and len(pool["five"]) == 1 and pool["five"] == pool["dynamic"],
        ungated_multi_set_delta=multi and pool["five"] != pool["dynamic"],
        main_multi_offered=len(main) > 1 and position["reason"] == "offer",
        main_multi_suppressed=len(main) > 1 and position["reason"] == "unchanged",
        main_multi_corroboration=len(main) > 1
        and any(r["binding"] == "corroboration_only" for r in main),
        planned=1,
        generated=generated,
        rejected=len(frame["rejected"]),
        merged=merged,
        main=len(main),
        main_present=bool(main),
        integrated=len(integrated),
        fallback=bool(integrated and not main),
        integrated_multi=len(integrated) > 1,
        offer=position["reason"] == "offer",
        reuse=position["reason"] == "reuse",
        unchanged=position["reason"] == "unchanged",
        main_overlap=bool(main_keys & extras),
        integrated_overlap=bool(set(integrated) & extras),
        main_missing_impact=any(r["binding"] == "impact_target_unverified" for r in main)
        and len(main) > 1,
        **{"native_" + k: v for k, v in metrics(m, len(main)).items() if main},
        wires=counts["bindings"],
        wire_rejected=counts["bindings"] - counts["admitted"],
        wire_merged=counts["admitted"] - len(rows) - pool["excluded_scopes"],
        excluded=pool["excluded_scopes"],
        direct=len(rows),
        direct_present=bool(rows),
        gate=bool(position["eligible"]),
        open_pool=bool(rows and permit),
        equal_goals=multi and len(goals) == 1,
        **{"pool_" + k: v for k, v in metrics(d, len(rows)).items() if rows},
        **{"eligible_" + k: v for k, v in metrics(d, len(rows)).items() if rows and permit},
    )
    digest = sha(encode([state, main, frame["rejected"], integrated, rows, m, d, permit, reason]))
    return dict(
        step=position["step"],
        seal=digest,
        stats=stats,
        permit=permit,
        targets=[
            (r["key"], [(t["candidate"], tuple(t["scope"]), t["axis"]) for t in r["targets"]])
            for r in rows
        ],
    )


def collect(rec, ref, path, tok, rt):
    original, source = replay.inspect_position, gap.proposals
    saved = {}
    generated = Counter()

    def proposals(ledger, *args):
        for proposal in source(ledger, *args):
            if hasattr(ledger, "priority_audit"):
                generated[id(ledger.priority_audit.frame)] += 1
            yield proposal

    def monitor(acc, item):
        pos = original(acc, item)
        if pos.get("planned"):
            saved[id(pos)] = capture(acc, pos, generated.pop(id(acc.ledger.priority_audit.frame), 0))
        return pos

    with patch.object(replay, "inspect_position", monitor), patch.object(gap, "proposals", proposals):
        s, panels = previous.collect(rec, ref, path, tok, rt)
    if s.strict:
        s.ranks = {arm: [saved[id(p)] for p in rows if p.get("planned")] for arm, rows in panels.items()}
        for arm, ranked in s.ranks.items():
            need([p["step"] for p in ranked] == [p["step"] for p in s.plans[arm]], "Planning alignment")
            if arm == "direct":
                need(
                    [p["step"] for p in ranked if p["stats"].get("eligible_base_unique")]
                    == [-r["step"] for r in s.arms[arm].obs if r["step"] < 0],
                    "Actual supplement drift",
                )
    return s, panels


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
            rules = rt.component.load_rules()
            for s, _ in data:
                if s.strict:
                    s.terminal = terminal(s, rt, rules)
        strict = [s for s, _ in data if s.strict]
        seal = sha(encode([(s.trace, s.ranks, s.terminal) for s in strict]))
        reference = fixture.read(BASE / "experiments/results/DISCRIMINATION110.json")
        need(sha(encode([(s.trace, s.plans) for s in strict])) == reference["plans"], "110 plan drift")
        need(
            encode(replay.report(data)) == encode(fixture.read(BASE / "experiments/results/INHERITANCE109.json")),
            "109 drift",
        )
        result = report(strict, reference, seal)
    print(encode(result))


def displayed(nodes, captured, cause):
    """Post-hoc explanation of finite displayed predicates only, not a new L verdict."""
    from cdea_filters import compare as relaxations

    result = relaxations(sorted(nodes), captured)
    if not result or cause not in captured or not captured[cause]:
        return {}
    active = {k: set(v) for k, v in captured.items() if v}
    own = active[cause]
    others = set().union(*(v for k, v in active.items() if k != cause))
    alone = result["alone"]
    return dict(
        full_displayed=own == nodes,
        own_witness=bool(alone[cause]),
        multiple_relaxations=bool(alone[cause] and any(alone[k] for k in active if k != cause)),
        partition=bool(len(active) == 2 and not own & others and own | others == nodes),
        balanced_partition=bool(len(active) == 2 and not own & others and len(own) == len(others)),
    )


def terminal(s, rt, rules):
    # Preserve the full-domain validator settings of 107, including the last extra receipt.
    from types import SimpleNamespace as NS
    from cdea_actions import condition_targets

    ledger = previous.PlacementLedger(s.ns, rt.component, rules)
    for row in s.arms["direct"].obs:
        ledger.append(NS(prompt="", **previous.step(row)))
    views = previous.evidence(ledger)
    table = []
    for c, info in ledger.evaluated:
        if info.get("candidate_source") != "observed" or not info.get("competition_scope_key"):
            continue
        cause = c.identity.partition("@")[0]
        placement = info.get("placement_domain", {})
        remaining = set(placement.get("remaining_nodes", ()))
        nodes = set(placement.get("nodes", ()))
        blocked = set(info.get("blocked_nodes", {}).get(cause, ()))
        captured = info.get("captured_placement_predicates", {}).get("blocked", {})
        table.append(
            dict(
                name=c.identity,
                scope=tuple(info["competition_scope_key"]),
                limit=info.get("link_limit"),
                checks=len(info.get("next_checks") or []),
                axes=sorted(condition_targets(info) or ()),
                partial=bool(blocked and blocked < nodes),
                residual=bool(remaining and remaining < nodes and blocked == remaining),
                displayed=displayed(nodes, captured, cause),
                unassigned=bool(info.get("next_checks") and not condition_targets(info)),
                joint=bool(info.get("placement_sets", {}).get("joint_cover_only")),
                template=bool(
                    info.get("placement_sets", {}).get("template_only_blockers", {}).get(cause)
                ),
            )
        )
    return dict(view=views, details=sorted(table, key=encode))


def gap_path(s, ref, correct):
    """Post-hoc coverage only, keeping exact (candidate,scope,axis) across time."""
    view = s.terminal["view"]
    need(previous.coverage(view, correct).items() <= ref["end"].items(), "Terminal alignment")
    if ref["only_wrong"]:
        axis = "M"
    elif ref["delayed"] and not ref["end"]["correct_link"]:
        axis = "L"
    else:
        return None
    keys = {
        (scope, n)
        for (scope, n), r in previous.local(view).items()
        if correct(n)
        and previous.has(r, "B" if axis == "M" else "BM")
        and r["proof"][axis]["verdict"] == "unknown"
    }
    need(keys, "No matching gap")
    end = [x for x in s.terminal["details"] if (x["scope"], x["name"]) in keys]
    need(end, "Missing validator")
    path = Counter()
    for p in s.ranks["direct"]:
        matches = [
            key
            for key, targets in p["targets"]
            if any((scope, n) in keys and k == axis for n, scope, k in targets)
        ]
        if not matches:
            continue
        multiple = len(p["targets"]) > 1
        path.update(
            positions=1,
            eligible=int(p["permit"]),
            multi=int(multiple),
            unique=int(not multiple and p["permit"]),
            ties=int(multiple and p["permit"]),
            changed=int(bool(p["stats"].get("eligible_dynamic_pick"))),
        )
    current = s.arms["direct"].current
    statuses = {current.get((n, scope, axis), {}).get("status") for scope, n in keys}
    return dict(
        axis=axis,
        **{k: path[k] for k in ("positions", "eligible", "multi", "unique", "ties", "changed")},
        open="open" in statuses,
        actionable="actionable" in statuses,
        declared=any(axis in x["axes"] and x["checks"] for x in end),
        any_check=any(x["checks"] for x in end),
        scope_residual_flag=any(x["limit"] == "residual_coverage_only" for x in end),
        **{
            k: any(x["displayed"].get(k, False) for x in end)
            for k in (
                "full_displayed",
                "own_witness",
                "multiple_relaxations",
                "partition",
                "balanced_partition",
            )
        },
        template_limit=any(
            x["limit"] == "effective_pod_affinity_not_independently_observed" for x in end
        ),
        **{
            k: any(x[k] for x in end) for k in ("partial", "residual", "unassigned", "joint", "template")
        },
    )


def summarize_paths(group):
    return dict(
        traces=len(group),
        cases=len({tuple(s.case) for s, g in group}),
        flags={k: sum(bool(g[k]) for s, g in group) for k in group[0][1] if k != "axis"}
        if group
        else {},
        positions=sum(g["positions"] for s, g in group),
        eligible=sum(g["eligible"] for s, g in group),
    )


def report(strict, reference, seal):
    from evaluation import load_ground_truth, prediction_scores

    history = {r["trace"]: r for r in reference["rows"]}
    groups = {k: [] for k in ("M", "M_wrong_draft", "L", "L_wrong_draft")}
    panels = {}
    for arm in ("v3", "direct"):
        totals = Counter()
        items = [(s, Counter(p["stats"])) for s in strict for p in s.ranks[arm]]
        for _, stats in items:
            totals.update(stats)
        units = previous.summarize(
            items,
            [
                "native_multi",
                "native_comparable",
                "pool_multi",
                "pool_cross",
                "eligible_multi",
                "eligible_comparable",
                "eligible_base_unique",
                "eligible_dynamic_pick",
                "eligible_dynamic_tie",
                "native_dynamic_pick",
            ],
        )
        panels[arm] = dict(totals=totals, units=units)
    rows = []
    for s in strict:
        ref = history[s.trace]
        label = load_ground_truth(REPO / "process-label/boutique" / s.case[0], s.case[1])

        def correct(name):
            cause, sep, obj = name.partition("@")
            return bool(
                sep and prediction_scores([dict(root_cause=cause, fault_object=obj)], label)["JRA"]
            )

        g = gap_path(s, ref, correct)
        if g:
            groups[g["axis"]].append((s, g))
            if not ref["draft"]:
                groups[g["axis"] + "_wrong_draft"].append((s, g))
        row = dict(trace=s.trace, draft=ref["draft"], gap=g)
        for arm in panels:
            items = s.ranks[arm]
            multi = [
                dict(
                    step=p["step"],
                    **{
                        k: v
                        for k, v in p["stats"].items()
                        if v
                        and (
                            k.startswith(("native_", "pool_", "eligible_"))
                            or k
                            in (
                                "main",
                                "direct",
                                "equal_goals",
                                "main_missing_impact",
                                "offer",
                                "unchanged",
                            )
                        )
                    },
                )
                for p in items
                if p["stats"].get("native_multi") or p["stats"].get("pool_multi")
            ]
            row[arm] = dict(
                planned=len(items),
                native=sum(p["stats"]["main"] for p in items),
                direct=sum(p["stats"]["direct"] for p in items),
                admitted=sum(p["stats"]["open_pool"] for p in items),
                multi=multi,
            )
        rows.append(row)
    return dict(
        seal=seal,
        traces=len(strict),
        cases=len({tuple(s.case) for s in strict}),
        panels=panels,
        gaps={k: summarize_paths(v) for k, v in groups.items()},
        rows=rows,
    )


if __name__ == "__main__":
    main()
