"""Post-hoc failure decomposition of verified phase 66 responses. No answer repair."""
from collections import Counter, defaultdict
import json
import os
from pathlib import Path

from blind_event_attribution import change
from blind_event_evidence import orders
from blind_node_review import dump, unique_object
from blind_three_arm import parse
from blind_three_main import inputs
from blind_three_partial import prefix
from branch_ledger import need


def inspect_joint(audit, claim, ids):
    """Test membership and receipt selection separately, without filling missing fields."""
    out = Counter()
    if not isinstance(claim, dict) or set(claim) != {"members", "sources"}:
        return Counter(no_claim=1)
    members, refs = claim["members"], claim["sources"]
    if not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in (members, refs)):
        return Counter(malformed=1)
    group = tuple(sorted(members))
    chosen = frozenset(refs)
    groups = audit.groups
    out["group_exact" if group in groups else "group_mismatch"] += 1
    out["invalid_member_id"] += int(not set(group) <= ids)
    out["unknown_source_id"] += int(not chosen <= set(audit.ids))
    out["repeated_refs"] += int(len(chosen) != len(refs))
    out["source_count_" + str(len(chosen))] += 1
    options = set().union(*(audit.options[g] for g in groups))
    out["sources_sufficient_for_some_group"] += int(chosen in options)
    out["missing_min_" + str(min(len(opt-chosen) for opt in options))] += 1
    out["candidate_fix_alone_sufficient"] += int(group not in groups and chosen in options)
    out["source_fix_alone_sufficient"] += int(group in groups and chosen not in options)
    out["both_fields_mismatch"] += int(group not in groups and chosen not in options)
    return out


def diagnose(slots, replies):
    counts = defaultdict(Counter)
    seen = {r["prompt_sha256"]: r["text"] for r in replies}
    for row, arm, key, _ in slots:
        if key not in seen:
            continue
        audit = row["audit"]
        body = row["body"]
        candidates = {p["id"]: p for p in body["candidates"]}
        facts = parse(row, arm, seen[key])
        need(facts["status"] == "selected", "Unexpected choice record")
        pick = candidates[facts["choice"]]
        parsed = json.loads(seen[key], object_pairs_hook=unique_object)
        where = "ordered" if orders(body["observations"][-1]) else "empty"
        c = counts[arm + "_" + where]
        c["n"] += 1
        c["draft_to_pick_" + change(row["lead"], pick)] += 1
        c["pick_in_group"] += int(any(pick["id"] in g for g in audit.groups))
        if arm == "C":
            c.update(inspect_joint(audit, parsed["joint"], set(candidates)))
            c["direction_" + facts["direction"]] += 1
            c["joint_" + facts["joint"]] += 1
        else:
            refs = set(parsed["evidence_ids"])
            c["span_count_" + str(len(refs))] += 1
            parents = {rid for rid, obs in zip(audit.ids, body["observations"][:-1], strict=True)
                       if any(s["id"] in refs for s in obs["spans"])}
            c["parent_subset_sufficient"] += int(any(frozenset(parents) in audit.options[g]
                                                     for g in audit.groups))
    return counts


if __name__ == "__main__":
    tmp = Path(os.environ["RUNNER_TEMP"])
    slots, _, _ = inputs(tmp/"saved.tar.gz")
    replies, _ = prefix(tmp, slots)
    print("AUDIT66 diagnostics", dump(diagnose(slots, replies)))
