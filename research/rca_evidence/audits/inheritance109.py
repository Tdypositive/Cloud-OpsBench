"""CDEA-03.3.2. Side-channel opportunity census on the paired native 107 replay."""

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
import fixed107 as fixed
from fixed107 import REPO, fixture, stage, engine, need, sha, encode
from replay_priority105 import v3
from dependencies108 import parameter, composition
from cdea_actions import select_check
from cdea_candidate_sets import usable_refs
from cdea_supplement import canonical
from cdea_priority import PriorityAudit, Target, direct_pool
from cdea_inheritance import Production, freeze, choose, vector
from observation_helpers import resource_type

BASE = REPO / "research/rca_evidence"


def chronological(ledger):
    """Forecast103 accepts positive chronological IDs. Renumber a view only."""
    refs = {r["step"]: i for i, r in enumerate(ledger.entries, 1)}
    if all(k == v for k, v in refs.items()):
        return ledger, refs
    original = list(refs)
    entries = [dict(r, step=refs[r["step"]]) for r in ledger.entries]
    evaluated = [
        (
            c,
            dict(
                info,
                next_checks=[
                    dict(w, basis=refs.get(w.get("basis"))) for w in info.get("next_checks") or ()
                ],
            ),
        )
        for c, info in ledger.evaluated
    ]
    return NS(
        entries=entries,
        steps=ledger.steps,
        namespace=ledger.namespace,
        state=ledger.state,
        raw=lambda i: ledger.raw(original[i - 1]),
        facts=lambda k: [(refs[j], x) for j, x in ledger.facts(k)],
        evaluated=evaluated,
    ), refs


def requirements(ledger, snapshot, valid):
    """Join blocked fields back to their actual validator wire; no synthetic goal.
    An untyped/ambiguous alternative prevents a necessity claim on that goal.
    """
    routes = {}
    for r in snapshot:
        if r["status"] != "blocked":
            continue
        scope = tuple(r["scope"])
        target = Target(r["candidate"], scope, r["axis"])
        origins = [
            info
            for c, info in ledger.evaluated
            if c.identity == target.candidate
            and info.get("candidate_source") == "observed"
            and tuple(info.get("competition_scope_key") or ()) == scope
        ]
        if len(origins) != 1:
            continue
        paths = []
        for req in r.get("requires", ()):
            wires = [
                w
                for w in origins[0].get("next_checks") or ()
                if w["tool"] == req["tool"]
                and w["basis"] == req["basis"]
                and w["basis"] in valid
                and all(w["arguments"].get(k) is None for k in req["fields"])
            ]
            kinds = {resource_type(w["arguments"]) for w in wires}
            if len(kinds) != 1 or not all(kinds) or not req["fields"]:
                break
            (kind,) = kinds
            paths.append(
                frozenset((scope, req["basis"], ledger.namespace, kind, f) for f in req["fields"])
            )
        else:
            if paths:
                routes[target] = tuple(paths)
    return routes


def producer(hint, basis, scopes, routes):
    """A predicted resource type alone never binds an unrelated diagnostic goal.
    For a prerequisite without its own direct credit, require one matching
    blocked source, scope, namespace, resource kind and missing field.
    """
    suffix = (basis, hint["namespace"], hint["resource"], hint["requires"])
    owners = {
        fact[0] for paths in routes.values() for path in paths for fact in path if fact[1:] == suffix
    }
    scopes = set(scopes) or owners
    if len(scopes) != 1 or (owners and not scopes <= owners):
        return None
    (scope,) = scopes
    return Production((scope, *suffix), action=hint["action"])


def inspect_position(acc, step):
    ledger, reg = acc.ledger, acc.registry
    record = acc.records[-1]
    result = dict(step=step.step_id, reason=record["reason"])
    if record["reason"] == "no_new_receipt":
        return result
    audit = ledger.priority_audit.frame
    need(audit["step"] == step.step_id, "Stale priority audit")
    ns = ledger.namespace
    valid = usable_refs(ledger)
    attempted = {canonical(e["tool"], e["args"], reg, ns) for e in ledger.entries}

    def key(w):
        k = canonical(w["tool"], w["arguments"], reg, ns)
        if not k or k in attempted or w["basis"] not in valid or select_check([w], ledger, reg)[0] != w:
            return None
        return k

    snapshot = ledger.gap_history.snapshot()
    state = {(r["candidate"], tuple(r["scope"]), r["axis"]): r for r in snapshot}
    diagnostic = direct_pool(snapshot, key, attempted)
    direct = defaultdict(set)
    wires = {}
    scopes = defaultdict(set)

    def add(w, targets):
        k = key(w)
        if k:
            wires[k, w["basis"]] = w
            for t in targets:
                target = Target(**t)
                scopes[k, w["basis"]].add(target.scope)
                direct[k].add(target)

    pairs = set()
    for item in diagnostic["rows"]:
        for w, t in zip(item["checks"], item["targets"], strict=True):
            add(w, [t])
        tool, args = item["key"]
        plan = dict(
            reason="selected",
            native=step.step_id,
            tool=tool,
            arguments=json.loads(args),
            checks=item["checks"],
            targets=item["targets"],
        )
        pair = composition(ledger, plan, reg)
        if pair:
            pairs.add((pair["action"], pair["companion"]))
    for item in audit["pool"]:
        add(item["check"], item["targets"])
    for item in record["frontier"]:
        if item.get("check"):
            add(item["check"], [])
    routes = requirements(ledger, snapshot, valid)
    # Include declared scoped first reads even if v3 did not surface them.
    # A batch companion has no direct priority just because it was declared.
    for c, info in ledger.evaluated:
        scope = tuple(info.get("competition_scope_key") or ())
        if not scope or info.get("candidate_source") != "observed":
            continue
        for w in [*(info.get("next_checks") or ()), *(info.get("advisor_read_batch") or ())]:
            k = key(w)
            if k:
                wires[k, w["basis"]] = w
                scopes[k, w["basis"]].add(scope)
    view, ids = chronological(ledger)
    predicted = set()
    edges = set()
    for (k, basis), w in wires.items():
        # Inspect each legal wire independently, even when not offered to the model.
        packet = dict(check=dict(w, basis=ids[basis]), refs=[ids[basis]])
        hint = parameter(view, dict(packet=packet, reason="offer", request=len(ids) + 1), reg)
        if not hint:
            continue
        need(hint["action"] == k, "Different normalized producer")
        predicted.add(k)
        edge = producer(hint, basis, scopes[k, basis], routes)
        if edge:
            edges.add(edge)
    bindings = {s for targets in direct.values() for s in (t.scope for t in targets)}
    bindings.update(t.scope for t in routes)
    bindings.update(e.output[0] for e in edges)
    # Count raw overlaps before gating. Neither policy may replace a native
    # query, v3 suggestion or a reuse message.
    raw = {k for k, _ in wires}
    overlap = any(k != other for k in predicted for other in direct)
    same = any(
        e.action != k and any(t.scope == e.output[0] for t in ts)
        for e in edges
        for k, ts in direct.items()
    )
    eligible = (
        record["reason"] == "no_admissible_check"
        and not record["frontier"]
        and not record["packet"]
        and ledger.actions[-1]["delta"]["kind"] != "repeat"
    )
    conflict = bool(
        ledger.state.get("conflicts")
        or ledger.state.get("conflicting_pods")
        or any(r["status"] == "conflict" for r in snapshot)
    )
    ambiguous = bool(
        diagnostic["excluded_scopes"] or any(len({t.scope for t in ts}) > 1 for ts in direct.values())
    )
    pools = []
    for scope in sorted(bindings, key=repr):
        pool = freeze(scope, state, direct, routes, edges, attempted=attempted, conflict=conflict)
        if pool:
            pools.append(pool)
    pool = pools[0] if len(pools) == 1 and not ambiguous else ()
    digest = sha(encode([[asdict(x) for x in batch] for batch in pools]))
    off, on = [choose(pool, inherit=enabled) for enabled in (False, True)]
    same_pool = sha(encode([[asdict(x) for x in batch] for batch in pools]))
    need(digest == same_pool, "Changed pool")
    changed = off != on
    same_pool_tie = bool(len(pool) > 1 and off is None and on is None)
    homogeneous = bool(
        same_pool_tie and len({(x.action[0], resource_type(json.loads(x.action[1]))) for x in pool}) == 1
    )
    all_equal = bool(same_pool_tie and len({vector(x, inherit=False) for x in pool}) == 1)
    target_sets_equal = bool(
        same_pool_tie and len({frozenset(direct.get(x.action, ())) for x in pool}) == 1
    )
    promoted = sum(vector(x, inherit=True) != vector(x, inherit=False) for x in pool)
    mixed = any(
        x.inherited is not None and any(y.direct and y.action != x.action for y in pool) for x in pool
    )
    hint = parameter(ledger, record, reg) if not any(i < 0 for i in ids) else None
    kind = "none"
    if hint:
        kind = "same_action" if hint["action"] in direct else "distinct" if direct else "no_direct"
    result.update(
        planned=1,
        raw_actions=len(raw),
        raw_multi=int(len(raw) > 1),
        direct_actions=len(direct),
        direct_multi=int(len(direct) > 1),
        has_direct=int(bool(direct)),
        forecast_actions=len(predicted),
        forecast_positions=int(bool(predicted)),
        novel_forecasts=len(predicted - direct.keys()),
        offered_prediction=kind,
        scoped_producers=len({e.action for e in edges}),
        distinct_overlap=int(overlap),
        same_scope_overlap=int(same),
        blocked=sum(r["status"] == "blocked" for r in snapshot),
        typed_blocked=len(routes),
        complements=len(pairs),
        multiple_scopes=int(len(pools) > 1),
        eligible=int(eligible),
        candidates=sum(map(len, pools)),
        new_candidates=sum(x.action not in direct for p in pools for x in p),
        inherited=sum(x.inherited is not None for p in pools for x in p),
        comparable=int(mixed),
        eligible_comparable=int(eligible and mixed),
        eligible_overlap=int(eligible and overlap),
        same_pool_tie=int(same_pool_tie),
        all_equal=int(all_equal),
        same_tool_kind=int(homogeneous),
        same_targets=int(target_sets_equal),
        eligible_tie=int(eligible and same_pool_tie),
        promoted=promoted,
        changed=int(changed),
        eligible_changed=int(changed and eligible),
        pool_sha256=digest,
    )
    return result


def collect(rec, ref, path, tok, rt):
    panels = {"v3": [], "direct": []}
    active = "v3"
    original, scripted = v3.advance, fixed.scripted

    def observe(acc, history, **kwargs):
        if active in panels and not hasattr(acc.ledger, "priority_audit"):
            acc.ledger.priority_audit = PriorityAudit()
        text = original(acc, history, **kwargs)
        if active in panels and history and history[-1].action_type == "tool":
            panels[active].append(inspect_position(acc, history[-1]))
        return text

    def script(rec, base, path, arm):
        nonlocal active
        active = arm
        return scripted(rec, base, path, arm)

    with patch.object(v3, "advance", observe), patch.object(fixed, "scripted", script):
        sample = fixed.collect(rec, ref, path, tok, rt)
    if sample.strict:
        for arm, rows in panels.items():
            need(
                [r["step"] for r in rows] == [r["step"] for r in sample.arms[arm].obs if r["step"] > 0],
                "Native positions did not align",
            )
    return sample, panels


def report(data):
    samples = [s for s, _ in data]
    strict = [(s, p) for s, p in data if s.strict]
    seal = sha(encode([(s.trace, p) for s, p in strict]))
    # Post-hoc only. The 108 reference covers actual v3 offers, not the
    # additional per-wire forecasts. No labels enter the live monitor.
    need(fixed.summarize(samples) == fixture.read(BASE / "experiments/results/FIXED107.json"), "Fixed 107 drift")
    prior = fixture.read(BASE / "experiments/results/IDENTITY108.json")["rows"]
    positions = {
        (s.trace, r["step"] + 1): r for s, p in strict for r in p["v3"] if r["reason"] == "offer"
    }
    need(len(positions) == len(prior), "Offer count drift")
    by_role = defaultdict(Counter)
    for ref in prior:
        r = positions[ref["trace"], ref["request"]]
        role = r["offered_prediction"]
        need((role != "none") == ref["predicted"], "108 prediction drift")
        by_role[role].update(offers=1, verified=int(ref["verified"]), dependent=int(ref["dependent"]))
    summaries = {}
    for arm in ("v3", "direct"):
        rows = [r for _, p in strict for r in p[arm]]
        counts = Counter()
        for row in rows:
            counts.update({k: v for k, v in row.items() if type(v) == int and k != "step"})
        summaries[arm] = dict(
            counts,
            positions=len(rows),
            traces=len(strict),
            tie_traces=sum(any(r.get("same_pool_tie") for r in p[arm]) for _, p in strict),
            tie_cases=len(
                {tuple(s.case) for s, p in strict if any(r.get("same_pool_tie") for r in p[arm])}
            ),
        )
    return dict(
        seal=seal,
        panels=summaries,
        prior=by_role,
        rows=[
            dict(trace=s.trace, arm=arm, **{k: v for k, v in r.items() if k != "pool_sha256"})
            for s, p in strict
            for arm, rows in p.items()
            for r in rows
            if r.get("direct_multi") or r.get("blocked") or r.get("distinct_overlap") or r.get("changed")
        ],
    )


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
        result = report(data)
    print(encode(result))


if __name__ == "__main__":
    main()
