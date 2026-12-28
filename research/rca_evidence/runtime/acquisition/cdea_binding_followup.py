"""Trace later independent findings citing an earlier binding receipt.

This is an audit of shared evidence, never a claim of necessity, model use,
or causal effect. Only surviving findings are exported. No policy input.
"""


def _same_receipt(ref, candidates, observed):
    if ref in candidates:
        return True
    # A validator can retain the last identical snapshot. Preserve the first
    # transition only when tool, arguments and raw digest all still match.
    source = observed.get(ref)
    if not source or not source.get("observation_sha256"):
        return False
    return any(all(observed[other].get(k) == source[k]
                   for k in ("tool", "args", "observation_sha256"))
               for other in candidates if observed.get(other))


def binding_followups(actions, observed, evaluated):
    """Match by candidate, polarity and receipt in append order (IDs may decrease)."""
    current = {c.identity: c for c, _ in evaluated if c.scope == "snapshot"}
    bound, result = {}, {}
    for action in actions:
        ref = action["ref"]
        if ref not in observed:
            continue
        changes = action["effect"]["attributed"]
        for row in changes:
            key, axis = row["candidate"], row["condition"]
            candidate = current.get(key)
            if (not candidate or axis not in ("M", "L") or
                    candidate.conditions["B"] != "supported" or
                    row["after"] not in ("supported", "refuted") or
                    candidate.conditions[axis] != row["after"]):
                continue
            finding = candidate.mechanism if axis == "M" else candidate.linkage
            cited = finding.positive if row["after"] == "supported" else finding.negative
            refs = set(row["refs"])
            if ref not in refs or not (refs | cited) <= observed.keys():
                continue
            if not _same_receipt(ref, cited, observed):
                continue
            earlier = bound.get(key)
            if earlier is None or earlier not in refs & cited & candidate.binding.positive:
                continue
            result.setdefault(earlier, []).append(dict(
                candidate=key, condition=axis, verdict=row["after"], later_ref=ref))
        # A single observation can bind an object and support a mechanism.
        # It cannot be its own downstream use.
        for row in changes:
            if (row["condition"] == "B" and row["after"] == "supported"
                    and ref in row["refs"]):
                bound[row["candidate"]] = ref
    return result
