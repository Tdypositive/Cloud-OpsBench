"""Share the aggregate status in the prompt while keeping each candidate and its refs."""
import json

from cdea_candidate_sets import bounded_view


def _size(view):
    return len(json.dumps(view, separators=(",", ":")).encode("utf-8"))


def _compact(group, full):
    if group.get("kind") != "aggregate_context" or not group["omitted_members"]:
        return group
    members = []
    seen = set()
    for member in full["members"]:
        if (set(member) != {"candidate", "status", "basis_refs"}
                or member["status"] != "aggregate_context_only"):
            return group
        name, refs = member["candidate"], member["basis_refs"]
        if (not isinstance(name, str) or not name or name in seen
                or not isinstance(refs, list) or not refs
                or any(type(r) is not int or r == 0 for r in refs)):
            return group
        seen.add(name)
        members.append(dict(candidate=name, refs=refs))

    # Historical readers require members[].candidate. Keep one row per
    # candidate in canonical order, with its own exact list of basis refs.
    compact = dict(group, omitted_members=0, member_status="aggregate_context_only",
                   members=members)
    return compact if _size(compact) <= _size(group) else group


def prompt_view(population):
    """Keep existing group order, limits on local findings, and overflow fallback."""
    view = bounded_view(population)
    view["sets"] = [_compact(group, full)
                    for group, full in zip(view["sets"], population["sets"])]
    return view
