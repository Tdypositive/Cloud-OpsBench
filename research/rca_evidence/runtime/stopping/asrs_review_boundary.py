"""Bind a numbered review to an unchanged draft and evidence boundary.

Reviewer agreement is a check on an already qualified proposal. It is not
a new observation, a substitute root cause, or global exclusion.
"""
from hashlib import sha256
from itertools import zip_longest

from performance_semantic_review import digest


def _observations(ledger):
    return [(entry, getattr(step, "observation", None))
            for entry, step in zip_longest(ledger.entries, getattr(ledger, "steps", ()), fillvalue=None)]


def _scope(ledger, state):
    metadata = getattr(state, "metadata", {})
    return {"namespace": getattr(ledger, "namespace", None),
            "question": getattr(state, "question", metadata.get("query"))}


def exact_snapshot(ledger, state, draft):
    return digest([_scope(ledger, state), draft, _observations(ledger)])


def _qualified_ids(gate):
    return ({gate.get("proposed")} | set(gate.get("material_rivals") or ())
            | set(gate.get("conflicting_candidates") or ()) | set(gate.get("unresolved_rivals") or ())
            | set(gate.get("local_bml_candidates") or ())) - {None}


def comparison_refs(evaluated, gate, extra_refs=()):
    """Receipts actually used by independent or locally qualified comparisons."""
    refs = set(extra_refs)
    ids = _qualified_ids(gate)
    for candidate, _ in evaluated:
        if candidate.identity in ids:
            for attr in ("binding", "mechanism", "linkage", "exclusion"):
                found = getattr(candidate, attr)
                refs.update(found.positive | found.negative | found.source_conflicts)
    refs.update((gate.get("bounded_certificate") or {}).get("coverage_refs", ()))
    return {r for r in refs if type(r) is int and r != 0}


def incident_basis_refs(packet):
    """Use the exact source/comparison scope and positive path witnesses only."""
    sources = packet.get("source_context", {}).get("sources", [])
    refs = {row.get("ref") for row in sources + packet.get("source_indications", [])}
    for row in packet.get("incident_path_witnesses", []):
        refs.update((row.get("incident_ref"), row.get("dependency_ref")))
    return {r for r in refs if type(r) is int and r != 0}


def _selected(ledger, refs):
    return [(e, raw) for e, raw in _observations(ledger)
            if isinstance(e, dict) and e.get("step") in refs]


def refs_current(ledger, refs):
    selected = _selected(ledger, refs)
    return len(selected) == len(refs) == len({e.get("step") for e, _ in selected}) and all(
        e.get("status") == "observed" and not e.get("error") and isinstance(raw, str)
        and e.get("observation_sha256") == sha256(raw.encode()).hexdigest()
        for e, raw in selected)


def _observed_content(ledger, refs):
    # Key on the current proof, without receipt ordinal or unrelated reads.
    return sorted({digest([e.get("tool"), e.get("args"), raw, e.get("observation_sha256"), e.get("facts")])
                   for e, raw in _selected(ledger, refs)
                   if e.get("status") == "observed" and not e.get("error")})


def revision_epoch(ledger, state, alternative):
    """One revision offer per independently qualified replacement and proof."""
    return digest([_scope(ledger, state), alternative.get("root_cause"), alternative.get("fault_object"),
                   alternative.get("qualification"), alternative.get("scope_key"),
                   _observed_content(ledger, set(alternative.get("comparison_refs", ())))])


def _packet_binding(packet):
    return {"lead": packet.lead, "candidates": packet.candidates,
            "observations": getattr(packet, "observations", None),
            "evidence": getattr(packet, "evidence", None)}


def packet_current(passed, rebuilt):
    return _packet_binding(passed) == _packet_binding(rebuilt)


def review_ticket(ledger, state, draft, packet, gate, purpose, refs):
    # Freshness binds the complete prompt/draft, even when its additional
    # context is deliberately excluded from the comparison identity.
    claim = {k: gate.get(k) for k in ("proposed", "qualification", "terminal_status",
                                       "conditions", "bounded_certificate")}
    certificate = claim["bounded_certificate"] or {}
    ids = _qualified_ids(gate)
    comparison = dict(claim,
        conditions={k: v for k, v in (claim["conditions"] or {}).items() if k in ids},
        bounded_certificate={
            "domain": certificate.get("domain"), "scope_key": certificate.get("scope_key"),
            "rivals": {name: witness.get("predicate")
                       for name, witness in certificate.get("rival_counterwitnesses", {}).items()},
        })
    key = digest([_scope(ledger, state), purpose, packet.lead, packet.candidates,
                  comparison, _observed_content(ledger, refs)])
    exact = digest([purpose, exact_snapshot(ledger, state, draft), _packet_binding(packet), claim])
    return key, exact


def numbered_verdict(reply, *, lead_id, attempt=None, transport_failed=False, fresh=True):
    """Interpret an already parsed review, without authorizing a Submit."""
    error = attempt.get("error") if isinstance(attempt, dict) else None
    if transport_failed or error == "request_failed":
        return "transport_failure"
    if not fresh:
        return "stale"
    if error == "incomplete_model_output":
        return "incomplete"
    if error is not None or not isinstance(reply, dict):
        return "invalid"
    verdict, candidate = reply.get("verdict"), reply.get("candidate_id")
    evidence = reply.get("evidence")
    if not isinstance(evidence, list) or (verdict in {"supported", "conflict"} and not evidence):
        return "invalid"
    if verdict == "supported":
        return "agrees" if candidate == lead_id else "different_candidate"
    if candidate != lead_id:
        return "invalid"
    if verdict in {"conflict", "rejected", "refuted"}:
        return "disagrees"
    if verdict in {"unknown", "undetermined"}:
        return "unresolved"
    return "invalid"


def stop_review_state(outcome):
    if outcome == "agrees":
        return "matched"
    if outcome in {"stale", "stale_at_entry"}:
        return "changed"
    if outcome in {"transport_failure", "incomplete", "invalid"}:
        return "invalid"
    return "rejected"
