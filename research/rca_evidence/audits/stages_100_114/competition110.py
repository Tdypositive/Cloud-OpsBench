"""Evidence-only cohort census. No labels, cost inputs or model-facing output."""

from itertools import combinations
from cdea_candidate_sets import _finding, usable_refs
from cdea_priority import direct_pool
from cdea_actions import select_check
from cdea_supplement import canonical


def evidence(ledger):
    refs = usable_refs(ledger)
    result = []
    for c, info in ledger.evaluated:
        scope = tuple(info.get("competition_scope_key") or ())
        observed = info.get("candidate_source") == "observed"
        proof = {k: _finding(info.get("conditions", {}).get(k, {}), refs) for k in "BMLX"}
        # Preserve finite-domain counterexamples, never promote them to global X.
        bounded = info.get("bounded_discrimination") or {}
        counters = []
        if bounded.get("coverage_refs") and set(bounded["coverage_refs"]) <= refs:
            for cause, w in bounded.get("rival_counterwitnesses", {}).items():
                if w.get("clear_nodes") and w.get("refs") and set(w["refs"]) <= refs:
                    counters.append((cause, sorted(w["refs"])))
        result.append(
            dict(
                name=c.identity,
                scope=scope,
                observed=observed,
                proof=proof,
                counters=sorted(counters),
                required=len(info.get("next_checks") or ())
                if info.get("all_next_checks_required")
                else 0,
            )
        )
    return sorted(result, key=lambda r: (r["name"], r["scope"]))


def has(row, axes):
    return all(row["proof"][k]["verdict"] == "supported" for k in axes)


def local(view):
    return {(r["scope"], r["name"]): r for r in view if r["observed"] and r["scope"]}


def joint(view, axes="BM"):
    return {key for key, r in local(view).items() if has(r, axes)}


def relations(view):
    rows = local(view)
    pairs = set()
    for a, b in combinations(sorted(joint(view)), 2):
        if a[0] != b[0]:
            continue
        for x, y in ((a, b), (b, a)):
            pairs.add(("shared", x, y))
            if has(rows[x], "BML"):
                if has(rows[y], "BML"):
                    pairs.add(("both_linked", x, y))
                elif rows[y]["proof"]["L"]["verdict"] == "unknown":
                    pairs.add(("one_linked", x, y))
                if any(cause == y[1].partition("@")[0] for cause, _ in rows[x]["counters"]):
                    pairs.add(("bounded", x, y))
    # A refutation must name a proposition in the same scope, not an absent rival.
    for a, b in combinations(sorted(joint(view, "B")), 2):
        if a[0] != b[0]:
            continue
        for x, y in ((a, b), (b, a)):
            for k in "ML":
                if has(rows[x], k) and rows[y]["proof"][k]["verdict"] == "refuted":
                    pairs.add(("split_" + k, x, y))
    return pairs


def inventory(view):
    bound = joint(view, "B")
    kinds = {p[0] for p in relations(view)}
    return dict(
        multiple_bound=len({s for s, _ in bound}) < len(bound),
        **{
            k: k in kinds
            for k in ("shared", "one_linked", "both_linked", "bounded", "split_M", "split_L")
        },
        conflict=any(
            f["verdict"] == "conflict" for r in local(view).values() for f in r["proof"].values()
        ),
        negative=any(f["negative"] for r in local(view).values() for f in r["proof"].values()),
    )


def plan(ledger, reg, view, eligible_tie):
    """Freeze all legal direct wires, before looking up even the first alternative."""
    valid = usable_refs(ledger)
    prior = {canonical(e["tool"], e["args"], reg, ledger.namespace) for e in ledger.entries}

    def key(w):
        k = canonical(w["tool"], w["arguments"], reg, ledger.namespace)
        if k and k not in prior and w["basis"] in valid and select_check([w], ledger, reg)[0] == w:
            return k

    pool = direct_pool(ledger.gap_history.snapshot(), key, prior)
    pairs = {(a, b) for kind, a, b in relations(view) if kind == "shared"}
    actions = []
    for item in pool["rows"]:
        goals = []
        for t, w in zip(item["targets"], item["checks"], strict=True):
            target = (tuple(t["scope"]), t["candidate"])
            goals.append((target, t["axis"], w["basis"], w["supports"], w["challenges"]))
        actions.append((item["key"], sorted(goals)))
    # 109 also admits independent-state corroboration offered in v3.
    for row in ledger.priority_audit.frame["pool"]:
        action = key(row["check"])
        if not action or not row["targets"] or any(action == k for k, _ in actions):
            continue
        w = row["check"]
        goals = [
            ((tuple(t["scope"]), t["candidate"]), t["axis"], w["basis"], w["supports"], w["challenges"])
            for t in row["targets"]
        ]
        actions.append((action, sorted(goals)))
    # Corroboration alone doesn't declare opposite predictions for a pair.
    corroborate = any(
        key(w)
        for c, info in ledger.evaluated
        if any(a == (tuple(info.get("competition_scope_key") or ()), c.identity) for a, b in pairs)
        for w in info.get("graded_competition_next_checks") or ()
    )
    return dict(
        actions=sorted(actions),
        probe=bool(eligible_tie),
        corroborate=corroborate,
        shared_target=any(target == a for _, goals in actions for target, *_ in goals for a, b in pairs),
    )


def change(old, new, ref):
    before, after = local(old), local(new)
    changed = set()
    for key in before.keys() & after.keys():
        for axis, f in after[key]["proof"].items():
            if f["verdict"] != before[key]["proof"][axis]["verdict"]:
                cited = any(ref in f[k] for k in ("positive", "negative", "source_conflicts"))
                changed.add((key, axis, cited))
    gained = relations(new) - relations(old)
    return dict(
        verdict=bool(changed),
        membership=before.keys() != after.keys(),
        **{"cited_" + k: any(axis == k and cited for _, axis, cited in changed) for k in "BMLX"},
        shared=any(k == "shared" for k, *_ in gained),
        split=any(k in ("split_M", "split_L") for k, *_ in gained),
        bounded=any(k == "bounded" for k, *_ in gained),
    )
