"""Read-only, label-free instrumentation of the current relative-advice gate."""
from collections import Counter, defaultdict
import json

import cdea_candidate_sets as sets

records = defaultdict(list)
case_name = None
_original = sets.comparison_update


def active(case):
    global case_name
    case_name = case


def examine(population, recent, evaluated, observed):
    result = _original(population, recent, evaluated, observed)
    if case_name is None:
        return result
    groups = [g for g in population["sets"] if g["kind"] == "bound_local" and g.get("scope")]
    stages = set()
    if not groups:
        stages.add("no_independently_bound_comparable_cohort")
    for group in groups:
        members = {m["candidate"]: m["conditions"] for m in group["members"]}
        if any(f["verdict"] == "conflict" or f.get("source_conflicts")
               for cond in members.values() for f in cond.values()):
            stages.add("conflict_blocks_cohort")
            continue
        qualified = [h for h, cond in members.items()
                     if all(cond[c]["verdict"] == "supported" and set(cond[c]["positive"]) & observed for c in "BML")]
        if not qualified:
            stages.add("no_candidate_with_bound_incident_link")
            continue
        if len(qualified) > 1:
            stages.add("multiple_candidates_with_bound_incident_link")
            continue
        lead, = qualified
        rivals = [h for h in members if h != lead]
        if any(members[h]["L"]["verdict"] != "refuted" for h in rivals):
            stages.add("at_least_one_rival_link_not_refuted")
            continue
        if any(not set(members[h]["L"]["negative"]) & set(members[lead]["L"]["positive"]) & observed for h in rivals):
            stages.add("no_common_validated_receipt_for_support_and_refutation")
            continue
        stages.add("common_linkage_witness_exists_at_prefix")
    declared = bool(result and result.get("relative_comparison_advice"))
    contrast = any(
        row.get("condition") == "L" and row.get("current_ref_bound")
        for receipt in recent for row in receipt["effect"].get("new_local_contrasts", [])
    )
    records[case_name].append((stages, bool(groups), declared, contrast,
                               bool(result and result.get("local_evidence_focus"))))
    return result


def install():
    assert sets.comparison_update is _original
    sets.comparison_update = examine


def report(case, responses):
    rows = records[case]
    counts = Counter(s for r in rows for s in r[0])
    result = dict(case=case, recorded_replies=responses, observed_state_prefixes=len(rows),
                  bounded_comparable_prefixes=sum(r[1] for r in rows),
                  local_focus_prefixes=sum(r[4] for r in rows),
                  delivered_relative_advice_prefixes=sum(r[2] for r in rows),
                  fresh_receipt_attributed_linkage_contrast_prefixes=sum(r[3] for r in rows),
                  reasons_by_prefix_nonexclusive=dict(counts),
                  reason_scope="prefix_counts_not_ground_truth_or_cause",
                  new_model_calls=0, official_labels_read=0)
    print("GATE_PUBLIC "+json.dumps(result,sort_keys=True),flush=True)
    return result


def placement(base):
    import cdea_placement_continuation_replay as replay
    install()
    original = replay.execute
    def tracked(root, case, dest, **kwargs):
        active(case)
        try:
            return original(root,case,dest,**kwargs)
        finally:
            active(None)
    replay.execute = tracked
    replay.privacy_guard(blind=True)
    replay.replay(base)
    for case in sorted(records):
        base_run=base/"runs"/case/"native_cdea"
        responses=len((base_run/"model.jsonl").read_text().splitlines())
        report(case,responses)
