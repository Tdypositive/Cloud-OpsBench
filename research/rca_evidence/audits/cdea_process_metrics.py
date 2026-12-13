"""Post-run CDEA process metrics. No scorer, model, benchmark or runtime imports.

  python cdea_process_metrics.py blind findings-label-free.json
  python cdea_process_metrics.py posthoc findings-label-free.json official-overlay.json
  python cdea_process_metrics.py state result.json  # trusted replay environment only

Use outputs of paired_cdea_forensic, not transcripts. 'state' takes a single
completed CDEA run and emits counts only. Never join fixed replay changes to
historical scores. Rates are micro counts with null for no opportunity.
"""
import argparse
from collections import Counter
import json
from pathlib import Path


BASE, EXP = "native_baseline", "native_cdea"
OPEN = {"unknown", "conflict"}
CLOSED = {"supported", "refuted"}


def rate(n, d):
    return {"numerator": n, "denominator": d, "rate": n / d if d else None}


def online_windows(online_evidence):
    """Count distinct (candidate, condition) gaps ever open, not repeated prompts.

    Include semantic changes as well as tool receipts. An added condition with
    no transition is unknown per OnlineLedger.transitions. Reopening, conflict
    and candidate disappearance are not closure. Terminal comparison rows are
    already scope- and binding-checked by diagnostic_effect.comparable_pairs.
    """
    state = online_evidence["state"]
    actions = state["A"]
    auto = {a["ref"] for a in actions if a["origin"] == "cdea" and a["status"] == "observed"}
    gaps = set()
    for delta in [a["delta"] for a in actions] + online_evidence["semantic_updates"]:
        added = {(h, k) for h in delta["added"] for k in "BMLX"}
        for h, k, before, after in delta["changes"]:
            if before in OPEN or after in OPEN:
                gaps.add((h, k))
            if after in CLOSED:
                added.discard((h, k))
        gaps.update(added)

    terminal = state["V"]
    closed = {(h, k) for h, k in gaps if terminal.get(h, {}).get(k) in CLOSED}
    withdrawn = sum(h not in terminal for h, k in gaps)
    pairs = state.get("local_candidate_comparisons", [])
    different = with_auto = 0
    for pair in pairs:
        contrasts = [c for c in pair["contrasts"] if c["condition"] in ("M", "L")
                     and c["positive_refs"] and c["negative_refs"]
                     and {c["supported"], c["refuted"]} == set(pair["candidates"])]
        different += bool(contrasts)
        with_auto += any(auto.intersection(c["positive_refs"] + c["negative_refs"])
                         for c in contrasts)
    return dict(gap_resolution=rate(len(closed), len(gaps)), withdrawn_gaps=withdrawn,
                candidate_distinction=rate(different, len(pairs)),
                distinction_with_automatic_witness=rate(with_auto, len(pairs)),
                scope="terminal tracked state; local contrast is not exclusion or rank")


def target(identity, axis):
    # Sanitizer placeholders merge unrelated identities. Never match on them.
    if not identity or axis not in ("B", "M", "L", "X"):
        return None
    cause, obj = identity
    if not cause or not obj or cause == "other_canonical_type" or obj == "other_object" or obj.endswith("/other"):
        return None
    return cause, obj, axis


def audit_actions(receipts):
    """One row per executed automatic read. No score or hidden reference inputs."""
    if len({r["ref"] for r in receipts}) != len(receipts):
        raise ValueError("duplicate receipt ref")
    for i, r in enumerate(receipts):
        if r["origin"] != "automatic":
            continue
        ref = r["ref"]
        observed = r["status"] == "observed"
        effect = r.get("effect")
        following = [f for f in receipts[i+1:] if f["origin"] == "automatic"]
        basis = observed and any(ref in f.get("basis_refs", []) for f in following)
        visible = set(r.get("verified_shadow_rounds", [])) & set(r.get("raw_exposure_rounds", []))
        cited = bool(visible.intersection(r.get("model_citation_rounds", [])))
        reused = bool(visible.intersection(r.get("identical_native_reuse_rounds", [])))
        changes = [c for c in r.get("candidate_change", []) if observed and ref in c["refs"]
                   and c["after"] in CLOSED and c["before"] != c["after"]]
        declared = [target(h, k) for h, k in r.get("declared_obligations", [])]
        known = set(declared) - {None}
        resolved = {target(c["change"], c["axis"]) for c in changes if c["before"] in OPEN}
        direct = bool(changes) or effect in ("receipt_bound_conflict", "receipt_bound_local_contrast")
        if not observed:
            outcome = "unavailable" if r["status"] in ("error", "unavailable") else "unknown"
        elif direct:
            outcome = "new_evidence"
        elif basis or reused:
            outcome = "downstream_use_only"
        elif effect in ("repeat", "no_tracked_diagnostic_effect") and all(
                "basis_refs" in f for f in following) and "identical_native_reuse_rounds" in r:
            outcome = "no_measured_contribution"
        else:
            outcome = "unknown"
        yield dict(ref=ref, outcome=outcome, exposed=observed and bool(visible),
                   citation=cited and observed, later_action_basis=basis, native_reuse=reused and observed,
                   declared=len(known), redacted_or_unmatched=declared.count(None),
                   resolved=len(known & resolved), observed=observed)


def summarize(actions):
    n = len(actions)
    outcomes = Counter(a["outcome"] for a in actions)
    visible = [a for a in actions if a["exposed"]]
    observed = [a for a in actions if a["observed"]]
    return dict(automatic_reads=n, outcomes=dict(outcomes),
                evidence_acquisition=rate(outcomes["new_evidence"], n),
                no_measured_contribution=rate(outcomes["no_measured_contribution"], n),
                unknown=outcomes["unknown"], unavailable=outcomes["unavailable"],
                declared_target_closure_yield=rate(sum(a["resolved"] for a in actions),
                                                  sum(a["declared"] for a in actions)),
                excluded_identity_or_axis=sum(a["redacted_or_unmatched"] for a in actions),
                verified_exposure=rate(len(visible), n),
                model_reference=rate(sum(a["citation"] for a in visible), len(visible)),
                executed_action_reference=rate(sum(a["later_action_basis"] or a["native_reuse"]
                                                   for a in observed), len(observed)),
                scope="receipt-bound changes; executed references are not causal effects",
                gap_resolution=None, candidate_distinction=None,
                missing="full gap histories and scoped pair sets require state mode")


def index(data):
    rows = {(r["case"], r["arm"]): r for r in data["rows"]}
    if not data["plan_id"] or len(rows) != len(data["rows"]):
        raise ValueError("missing plan or duplicate case/arm")
    return rows


def blind(data):
    if data["label_reads"] != 0 or data["provider_calls"] != 0:
        raise ValueError("not a blind offline archive")
    rows = index(data)
    report = {}
    for arm in sorted({a for _, a in rows}):
        cases = {case: list(audit_actions(row["receipts"]))
                 for (case, a), row in rows.items() if a == arm}
        report[arm] = dict(summary=summarize([r for rs in cases.values() for r in rs]),
                           actions_by_case=cases)
    return report


def transitions(pairs):
    """Rank is 1-based. A scored miss (None) is not an invented rank k+1."""
    return dict(pairs=len(pairs),
                corrected=rate(sum(a != 1 and b == 1 for a, b in pairs),
                               sum(a != 1 for a, b in pairs)),
                regressed=rate(sum(a == 1 and b != 1 for a, b in pairs),
                               sum(a == 1 for a, b in pairs)),
                rank_improvement_before_minus_after=[a-b if a and b else None for a, b in pairs],
                entered=sum(a is None and b is not None for a, b in pairs),
                exited=sum(a is not None and b is None for a, b in pairs))


def check_rank(rank, candidates):
    if not candidates or (rank is not None and (type(rank) is not int or not 1 <= rank <= len(candidates))):
        raise ValueError("invalid scored rank or missing candidate list")
    return rank


def posthoc(data, overlay):
    """Use only the frozen scorer's pair ranks, not string equality on redactions.

    An optional separately scored pre_read_exact_pair_rank requires a matched
    pre_read_top3 snapshot from that very arm. Proposals are not ranked drafts.
    """
    rows, labels = index(data), index(overlay)
    if (data["plan_id"] != overlay["plan_id"] or rows.keys() != labels.keys()
            or overlay["unchanged_scorer"] is not True or overlay["no_reuse_in_diagnosis"] is not True):
        raise ValueError("overlay does not match the sealed audit")
    ranks, within = {}, []
    for key, label in sorted(labels.items()):
        row = rows[key]
        rank = check_rank(label["exact_pair_rank"], row["top3"])
        if label["official"]["JRA"] != int(rank == 1):
            raise ValueError("rank inconsistent with official top-1")
        ranks[key] = rank
        if key[1] == EXP and "pre_read_exact_pair_rank" in label and row.get("pre_read_top3"):
            before = check_rank(label["pre_read_exact_pair_rank"], row["pre_read_top3"])
            within.append((before, rank))

    by_arm = {}
    for arm in sorted({a for _, a in rows}):
        final = {case: r for (case, a), r in ranks.items() if a == arm}
        by_arm[arm] = dict(final_ranks=final, coverage=rate(sum(r is not None for r in final.values()), len(final)),
                           official_top1=rate(sum(r == 1 for r in final.values()), len(final)))
    common = sorted(case for case, a in rows if a == EXP and (case, BASE) in rows)
    paired = [(ranks[c, BASE], ranks[c, EXP]) for c in common]
    return dict(by_arm=by_arm, paired_case_order=common,
                between_arms_baseline_to_cdea=transitions(paired),
                within_cdea_pre_read_to_final=transitions(within) if within else None,
                missing_pre_read_snapshots=sum(a == EXP for _, a in rows) - len(within),
                scope="paired final outcomes are not within-run changes or causal attribution")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("blind", "posthoc", "state"))
    parser.add_argument("input", type=Path)
    parser.add_argument("overlay", nargs="?", type=Path)
    args = parser.parse_args()
    if (args.mode == "posthoc") != bool(args.overlay):
        parser.error("only posthoc requires the official overlay")
    data = json.loads(args.input.read_text())
    if args.mode == "state":
        out = online_windows(data["online_evidence"])
    elif args.mode == "blind":
        out = blind(data)
    else:
        out = posthoc(data, json.loads(args.overlay.read_text()))
    print(json.dumps(out, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
