"""Offline attribution at the first divergent read, plus presentation-only probes."""
from collections import Counter, defaultdict
from copy import deepcopy
import json
from types import SimpleNamespace as NS
from unittest.mock import patch

from adapters import engine, REPO
from asrs_snapshot import evaluate_snapshot
from cdea_online_state import OnlineLedger, evaluate
from diagnostic_effect import comparable_pairs
from evidence_ledger import EvidenceLedger
from semantic_fact_shadow import SemanticShadow, visible_receipts
from question_delivery import changed_histories, digest, key, receipts, replay, AUTO_MARKER


def observe(case, journal, enabled, targets):
    before, frames = [], []
    append, capture = OnlineLedger.append, SemanticShadow.capture

    def track(ledger, step):
        if step.step_id < 0:
            row = dict(tool=step.action_name, arguments=step.action_input, observation=step.observation)
            if key(row) in targets and not before:
                before.append((ledger.namespace, deepcopy(ledger.steps), deepcopy(ledger.state["V"])))
        return append(ledger, step)

    def inspect(shadow, step_id, prompt, ledger, projected_history, automatic, **kwargs):
        capture(shadow, step_id, prompt, ledger, projected_history, automatic, **kwargs)
        rows = receipts(prompt)
        assert rows == automatic
        full = shadow.pending[2]
        native = {r: v for r,v in full.items() if r >= 0}
        prefix = prompt.rsplit(AUTO_MARKER, 1)[0]
        aliases = {}
        for row in rows:
            raw = row["observation"]
            for ref, (entry, text) in native.items():
                if (raw and raw == text and raw in prefix and entry["tool"] == row["tool"]
                        and entry["args"] == row["arguments"]):
                    aliases[row["ref"]] = ref
                    break
        frames.append((digest(prompt), aliases, set(full)))

    with patch.object(OnlineLedger, "append", track), patch.object(SemanticShadow, "capture", inspect):
        prompts = replay(case, journal, enabled)
    assert [digest(p) for p in prompts] == [f[0] for f in frames]
    assert len(before) == 1
    return prompts, frames, before[0]


def packet(prompts, wanted):
    seen, batch = set(), []
    remaining = wanted.copy()
    for p in prompts:
        for row in receipts(p):
            ref, k = row["ref"], key(row)
            if ref not in seen and remaining[k]:
                batch.append(row)
                remaining[k] -= 1
            seen.add(ref)
    assert not sum(remaining.values())
    return batch


def validate(frozen, bundle, component, rules):
    # No arm label, historical reply after divergence or expected answer is supplied.
    ns, steps, candidates = frozen
    ledger = EvidenceLedger(ns)
    for step in steps:
        ledger.append(step)
    base = min([0]+[s.step_id for s in steps])
    for i, row in enumerate(bundle, 1):
        ledger.append(NS(step_id=base-i, action_name=row["tool"],
                         action_input=row["arguments"], observation=row["observation"], error=None))
    results = []
    for h in sorted(candidates):
        cause, obj = h.split("@", 1)
        results.append(evaluate_snapshot(ledger, dict(root_cause=cause, fault_object=obj),
                                         component, rules, observable=True))
    questions, values, _ = evaluate(results)
    assert set(values) == set(candidates)
    direct = sum(any(r < base for tag in ("positive","negative","source_conflicts") for r in finding[tag])
                 for q in questions.values() for finding in q["conditions"].values())
    pairs = comparable_pairs(questions)
    return values, direct, len(pairs), sum(bool(p["contrasts"]) for p in pairs)


def summarize(frozen, packets, component, rules, stats):
    baseline, _, eligible, contrasts = validate(frozen, [], component, rules)
    assert baseline == frozen[2]
    stats["candidate_counts"][len(baseline)] += 1
    stats["base"]["comparable_pairs"] += eligible
    stats["base"]["contrasts"] += contrasts
    for label, bundle in packets.items():
        values, direct, pairs, contrasts = validate(frozen, bundle, component, rules)
        out = stats[label+"_frozen"]
        out["observations"] += len(bundle)
        out["cited_conditions"] += direct
        out["comparable_pairs"] += pairs
        out["contrasts"] += contrasts
        for h, axes in values.items():
            for axis, status in axes.items():
                out[axis+"_"+status] += 1
                out["changes"] += status != baseline[h][axis]


def presentation(prompts, frames, targets, stats, label):
    seen = set()
    out = stats[label+"_presentation"]
    for prompt, (_, aliases, visible) in zip(prompts, frames, strict=True):
        rows = receipts(prompt)
        out["requests"] += 1
        if not rows:
            continue
        prefix, original = prompt.rsplit(AUTO_MARKER, 1)
        def encode(data):
            return json.dumps(data, ensure_ascii=False, separators=(",",":"))
        assert encode(rows) == original
        out["auto_requests"] += 1
        repeats = [r for r in rows if r["ref"] in seen]
        out["repeat_rows"] += len(repeats)
        out["first_rows"] += len(rows)-len(repeats)
        for row in repeats:
            ref = row["ref"]
            raw = row["observation"]
            if ref in visible:
                out["repeat_visible"] += 1
                out["without_native_alias"] += ref not in aliases
                out["no_other_verbatim_in_body"] += not raw or raw not in prefix
                if key(row) in targets:
                    out["target_repeat_visible"] += 1
                    out["target_without_alias"] += ref not in aliases
        for policy in ("all", "alias_only"):
            removed = {r["ref"] for r in repeats if policy == "all" or r["ref"] in aliases}
            kept = [r for r in rows if r["ref"] not in removed]
            out[policy+"_lost_refs"] += len(removed & visible)
            out[policy+"_affected_requests"] += bool(removed & visible)
            out[policy+"_bytes_removed"] += len(original.encode())-len(encode(kept).encode())
        seen.update(row["ref"] for row in rows)


def main():
    stats = defaultdict(Counter)
    experiments = []
    for case, journal, on, off in changed_histories():
        a, af, frozen = observe(case, journal, True, on)
        b, bf, _ = observe(case, journal, False, off)
        first = next(i for i, (x,y) in enumerate(zip(a,b,strict=True)) if x != y)
        # The added log is the first differential evidence, before the two histories split.
        assert any(key(r) in on for r in receipts(a[first]))
        assert not any(key(r) in off for r in receipts(b[first]))
        assert all(not any(key(r) in on or key(r) in off for r in receipts(p)) for p in a[:first])
        experiments.append((frozen, dict(on=packet(a,on), off=packet(b,off))))
        presentation(a, af, on, stats, "on")
        presentation(b, bf, off, stats, "off")
    with engine(REPO) as rt:
        rules = rt.component.load_rules()
        for frozen, packets in experiments:
            summarize(frozen, packets, rt.component, rules, stats)
    for name, counts in sorted(stats.items()):
        print("PROBE", name, json.dumps(counts, sort_keys=True))
    assert len(experiments) == 4
    assert stats["on_frozen"]["observations"] == 4
    assert stats["off_frozen"]["observations"] == 16


if __name__ == "__main__":
    main()
