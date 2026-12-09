"""Receipt-bound offline CDEA effect audit; not a diagnostic policy.

Only observed prefixes are evaluated. No terminal predictions, labels, future
observations, additional tools or model calls are supplied to the validators.
A state transition is a validator result, not an independent causal finding.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from types import SimpleNamespace

from asrs_relations import assess_relation

FIELDS = {"B": "binding", "M": "mechanism", "L": "linkage", "X": "exclusion"}


def snapshot(evaluated):
    states, info, candidates = {}, {}, {}
    for c, detail in evaluated:
        key = (c.scope, c.identity)
        if key in states:
            raise ValueError("Duplicate evaluated candidate")
        candidates[key], info[key] = c, detail
        states[key] = {
            "conditions": {k: (str(f.verdict.value),
                frozenset(f.positive) | frozenset(f.negative) | frozenset(f.source_conflicts))
                for k, attr in FIELDS.items() for f in (getattr(c, attr),)},
            "readiness": ((detail.get("semantic_review_readiness") or {}).get("status"),
                          detail.get("code_review_readiness"), detail.get("code_effect_context_status")),
            "effect": detail.get("competition_scope_key"),
        }
    pairs = {}
    for key, lead in candidates.items():
        if not all(lead.conditions[k] == "supported" for k in "BML"):
            continue
        for other, rival in candidates.items():
            if key == other or key[0] != other[0]:
                continue
            relation = assess_relation(lead, info[key], rival, info[other])
            if relation.same_effect_scope:
                pairs[key, other] = (relation.relation.value, relation.obligation.value,
                    frozenset((relation.witness or {}).get("refs", ())))
    return states, pairs


def difference(before, after, ref):
    old, old_pairs = before
    new, new_pairs = after
    transitions, bound, counts = Counter(), Counter(), Counter()
    direct_local_refutations = set()
    for key in old.keys() & new.keys():
        if old[key]["readiness"] != new[key]["readiness"]:
            counts["semantic_readiness_changes"] += 1
        for field in FIELDS:
            a, _ = old[key]["conditions"][field]
            b, refs = new[key]["conditions"][field]
            if a == b:
                continue
            transition = a + "->" + b
            transitions[field + ":" + transition] += 1
            if ref not in refs:
                continue
            bound[field + ":" + transition] += 1
            if a == "unknown" and b in {"supported", "refuted"}:
                counts["receipt_bound_unknown_resolutions"] += 1
            if b == "conflict":
                counts["receipt_bound_conflicts_discovered"] += 1
            if field in "BML" and a != "refuted" and b == "refuted":
                direct_local_refutations.add(key)
    for pair in old_pairs.keys() & new_pairs.keys():
        a, b = old_pairs[pair], new_pairs[pair]
        # Compare only an unchanged, explicitly shared effect scope.
        lead, rival = pair
        if not (old[lead]["effect"] == old[rival]["effect"] ==
                new[lead]["effect"] == new[rival]["effect"]):
            continue
        if a[:2] != b[:2]:
            counts["same_effect_relation_changes"] += 1
            if (a[1] in {"blocking", "unresolved"} and
                    ((b[1] == "local_refutation" and rival in direct_local_refutations)
                     or (b[1] == "certificate_required" and ref in b[2]))):
                counts["receipt_bound_competition_progress"] += 1
    counts["new_candidates"] = len(new.keys() - old.keys())
    counts["removed_candidates"] = len(old.keys() - new.keys())
    counts["new_same_effect_pairs"] = len(new_pairs.keys() - old_pairs.keys())
    counts["removed_same_effect_pairs"] = len(old_pairs.keys() - new_pairs.keys())
    changed = bool(transitions or any(counts.values()))
    return {"condition_transitions": dict(sorted(transitions.items())),
            "receipt_bound_transitions": dict(sorted(bound.items())),
            **{k: counts[k] for k in (
                "receipt_bound_unknown_resolutions", "receipt_bound_conflicts_discovered",
                "receipt_bound_competition_progress", "same_effect_relation_changes",
                "semantic_readiness_changes", "new_candidates", "removed_candidates",
                "new_same_effect_pairs", "removed_same_effect_pairs")},
            "tracked_state_changed": changed,
            "receipt_bound_verdict_or_competition_progress": bool(
                bound or counts["receipt_bound_competition_progress"])}


def source_input_state(ledger, app):
    """Track displayed-source input independently of candidate enumeration."""
    from performance_code_scope import ledger_source_scope
    scope = ledger_source_scope(ledger, app)
    return {k: scope[k] for k in ("status", "listed_count", "observed_count",
                                   "conflict_count", "listing_refs", "source_refs")}


def source_input_delta(before, after, ref):
    return {
        "source_listing_newly_verified": ref in after["listing_refs"] and before["listed_count"] is None
            and after["listed_count"] is not None,
        "new_displayed_files": max(0, after["observed_count"] - before["observed_count"])
            if ref in after["source_refs"] else 0,
        "displayed_source_batch_completed": before["status"] != "all_listed_sources_observed"
            and after["status"] == "all_listed_sources_observed" and ref in after["source_refs"],
        "source_scope_conflict_discovered": after["status"] in {"conflicting_listing", "conflicting_source"}
            and (before["status"] != after["status"] or after["conflict_count"] > before["conflict_count"]),
    }


def audit_receipts(ledger, observations, entries, advice, evaluate):
    """Rebuild every prefix, identify only CDEA-owned actual reads by receipt.

    ASRS-owned automatic reads still enter subsequent prefixes, but are not
    attributed to CDEA. Attempted reads with no usable return stay in the
    denominator; no-read plans are counted separately.
    """
    if ledger.entries:
        raise ValueError("Expected empty replay ledger")
    owned, statuses = {}, Counter()
    for record in advice:
        statuses[record["status"]] += 1
        if record["status"] != "read":
            continue
        read = record["read"]
        receipt = read["receipt"]
        ref = receipt["step"]
        if (type(ref) is not int or ref >= 0 or ref in owned or read["status"] != "read"
                or read["action"] != {"tool": receipt["tool"], "arguments": receipt["args"]}):
            raise ValueError("Invalid or duplicate CDEA receipt ownership")
        owned[ref] = receipt
    results, seen = [], set()
    for row, entry in zip(observations, entries, strict=True):
        ref = row["step"]
        if ref in seen:
            raise ValueError("Duplicate receipt in archive")
        seen.add(ref)
        if ref in owned and owned[ref] != entry:
            raise ValueError("CDEA read does not match ledger")
        before = snapshot(evaluate(ledger)) if ref in owned else None
        app = row["arguments"].get("app_name")
        source_read = (ref in owned and row["tool"] in {"ListCodeFiles", "GetSourceCode"}
                       and isinstance(app, str) and bool(app))
        source_before = source_input_state(ledger, app) if source_read else None
        ledger.append(SimpleNamespace(step_id=ref, action_name=row["tool"],
            action_input=row["arguments"], observation=row["observation"], error=row["error"]))
        if (ledger.entries[-1] != entry or row["status"] != entry["status"]
                or row["observation_sha256"] != entry["observation_sha256"]):
            raise ValueError("Archived observation cannot be reconstructed exactly")
        if ref in owned:
            usable = entry["status"] == "observed" and not entry["error"]
            delta = difference(before, snapshot(evaluate(ledger)), ref)
            source_delta = source_input_delta(source_before, source_input_state(ledger, app), ref) if source_read else None
            results.append({"ref": ref, "tool": row["tool"], "usable_observation": usable,
                            "displayed_source_input": source_delta,
                            **delta})
    if not owned.keys() <= seen:
        raise ValueError("Missing CDEA-owned receipt")
    n = len(results)
    usable = sum(r["usable_observation"] for r in results)
    return {"scope": "observed_prefix_validator_state_not_independent_causal_effect",
            "cdea_read_attempts": n, "usable_observations": usable,
            "unusable_observations": n - usable, "acquisition_statuses": dict(statuses),
            "usable_reads_with_tracked_change": sum(r["usable_observation"] and r["tracked_state_changed"] for r in results),
            "usable_reads_without_tracked_change": sum(r["usable_observation"] and not r["tracked_state_changed"] for r in results),
            "usable_reads_with_receipt_bound_progress": sum(r["usable_observation"] and r["receipt_bound_verdict_or_competition_progress"] for r in results),
            "usable_reads_with_competition_progress": sum(r["usable_observation"] and bool(r["receipt_bound_competition_progress"]) for r in results),
            "usable_reads_with_source_input_progress": sum(
                r["usable_observation"] and any((r["displayed_source_input"] or {}).values()) for r in results),
            "displayed_source_batches_completed": sum(
                bool((r["displayed_source_input"] or {}).get("displayed_source_batch_completed")) for r in results),
            "new_displayed_files": sum((r["displayed_source_input"] or {}).get("new_displayed_files", 0) for r in results),
            "reads": results, "live_model_requests": 0}


def audit_run(root, run):
    from adapters import engine
    from evidence_ledger import EvidenceLedger
    from asrs_snapshot import evaluate_snapshot_candidates
    def read(name):
        return json.loads((run / name).read_text(encoding="utf-8"))
    # Only the namespace is used from trace metadata; never read Submit or score.
    namespace = read("trace.json")["metadata"]["namespace"]
    with engine(root) as runtime:
        rules = runtime.component.load_rules()
        return audit_receipts(EvidenceLedger(namespace), read("observations.json"),
            read("ledger.json"), read("advice.json"), lambda ledger:
            evaluate_snapshot_candidates(ledger, [], runtime.component, rules, observable=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    report = audit_run(args.root.resolve(), args.run.resolve())
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "reads"}))


if __name__ == "__main__":
    main()
