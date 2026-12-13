"""Offline semantic proposal admission. No model call, tool dispatch or stop authority.

A literal citation can be checked mechanically; its semantic interpretation
cannot. Keep proposal edges separate from independently verified B/M/L/X.
All receipt references must belong to the actual model-visible prefix.
"""
import hashlib
import json
from evidence_span_handles import bind_handle

MARKER = "Evidence-Proposals: "
CONDITIONS = ("B", "M", "L", "X")
FIELDS = {"object", "mechanism", "interpretation", "condition", "direction", "citations"}


def _hash(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _stable(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parse_protocol(thought):
    """Distinguish omission, explicit empty, and malformed JSON without repair."""
    if not isinstance(thought, str):
        return "omitted", []
    lines = [line[len(MARKER):] for line in thought.splitlines() if line.startswith(MARKER)]
    if not lines:
        return "omitted", []
    if len(lines) != 1:
        return "duplicate_blocks", []
    try:
        rows = json.loads(lines[0])
    except (ValueError, RecursionError):
        return "invalid_json", []
    if not isinstance(rows,list):
        return "invalid_container", []
    # One compact row encodes the same fields as a single-citation claim.
    # Validate every field and bind the literal excerpt through admit as usual.
    if len(rows) == 1 and isinstance(rows[0], list) and len(rows[0]) == 6:
        obj, mechanism, condition, direction, handle, interpretation = rows[0]
        rows = [dict(object=obj, mechanism=mechanism, condition=condition,
                     direction=direction, interpretation=interpretation,
                     citations=[dict(span_id=handle)])]
    elif len(rows) == 1 and isinstance(rows[0], list) and len(rows[0]) == 7:
        obj, mechanism, condition, direction, ref, quote, interpretation = rows[0]
        rows = [dict(object=obj, mechanism=mechanism, condition=condition,
                     direction=direction, interpretation=interpretation,
                     citations=[dict(ref=ref, quote=quote)])]
    return ("submitted" if rows else "explicit_empty"), rows


def parse_thought(thought):
    """Legacy-compatible strict parser; never infer a condition from prose."""
    return parse_protocol(thought)[1]

def _text(value):
    return isinstance(value, str) and bool(value.strip())


def bind_citation(citation, visible):
    """Bind a verbatim unique span to a visible observed receipt and its hash.

    visible maps a receipt ref to (entry, exact raw string). It must be built
    from the actual delivered prompt prefix, not the end-of-run ledger.
    """
    if not isinstance(citation, dict) or set(citation) != {"ref", "quote"}:
        return None
    ref, quote = citation["ref"], citation["quote"]
    if type(ref) is not int or ref == 0 or not _text(quote) or ref not in visible:
        return None
    entry, raw = visible[ref]
    if (entry.get("step") != ref or entry.get("status") != "observed"
            or not isinstance(raw, str) or _hash(raw) != entry.get("observation_sha256")):
        return None
    start = raw.find(quote)
    if start < 0 or raw.find(quote, start + 1) >= 0:
        return None
    return {"ref": ref, "start": start, "end": start + len(quote),
            "quote": quote, "observation_sha256": _hash(raw),
            "tool": entry["tool"], "arguments": entry["args"]}


def admit(row, visible, spans=None):
    if not isinstance(row, dict) or set(row) != FIELDS:
        return None, "invalid_schema"
    if not all(_text(row[k]) for k in ("object", "mechanism", "interpretation")):
        return None, "invalid_text"
    if row["condition"] not in CONDITIONS or row["direction"] not in ("supports", "refutes"):
        return None, "invalid_relation"
    citations = row["citations"]
    if not isinstance(citations, list) or not citations:
        return None, "missing_citation"
    if spans is None:  # replay/research compatibility with historical prompts
        bound = [bind_citation(c, visible) for c in citations]
    else:
        if len(citations) != 1 or not isinstance(citations[0],dict) or set(citations[0]) != {"span_id"}:
            return None, "invalid_span_reference"
        bound = [bind_handle(citations[0]["span_id"], visible, spans)]
    if any(c is None for c in bound):
        return None, "unbound_citation"
    # Identical contents are not independent support, regardless of ref count.
    # Preserve all trace refs; never infer independence from different hashes.
    sources = sorted({c["observation_sha256"] for c in bound})
    candidate = _hash(_stable([row["object"].strip(), row["mechanism"].strip()]))
    result = {k: row[k] for k in ("object", "mechanism", "interpretation", "condition", "direction")}
    result.update(candidate=candidate, citations=bound, source_hashes=sources,
                  status="citation_bound_semantics_unverified")
    return result, None


def evaluate_thought(thought, visible, spans=None):
    proposals, rejected = [], []
    for row in parse_thought(thought):
        result, reason = admit(row, visible, spans)
        if reason:
            rejected.append(reason)
        else:
            proposals.append(result)
    return {"proposals": proposals, "rejected": rejected}


def candidate_view(proposals):
    """Tentative candidates with traceable model-claimed support/refutation.

    No promotion to verified facts or verdicts; no fuzzy entity merging.
    Multiple citations of the same content never count as independent votes.
    """
    out = {}
    for p in proposals:
        h = out.setdefault(p["candidate"], {
            "object": p["object"], "mechanism": p["mechanism"],
            "status": "proposed", "edges": [],
            "verdicts": {c: "unknown" for c in CONDITIONS}})
        edge = {k:p[k] for k in ("interpretation", "condition", "direction", "source_hashes", "citations")}
        if edge not in h["edges"]:
            h["edges"].append(edge)
    return out


def four_value(supported, refuted):
    """Combine independently validated, active evidence, not model claims."""
    if supported and refuted:
        return "conflict"
    if supported:
        return "supported"
    if refuted:
        return "refuted"
    return "unknown"
