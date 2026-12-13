"""Lossless factoring of repeated, all-unknown diagnostic matrices.

The model is stateless. Each packet still carries every location, scope,
alternative and receipt, without depending on a previous prompt.
"""
import json


def _bytes(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()


def fold(question):
    q = question
    comparison = q.get("location_comparison", {})
    rows = comparison.get("rows", [])
    placement = q.get("placement", {})
    if (q.get("goal") != "explain_network_scope_and_mechanism" or len(rows) < 2
            or placement.get("conflicting_pod_count") or not q.get("basis_refs")
            or not comparison.get("direct_evidence_status")
            or set(comparison["direct_evidence_status"].values()) != {"no_validated_source"}):
        return q
    first = rows[0].get("independent_candidate_verdicts", {})
    unknown = dict.fromkeys("BMLX", "unknown")
    if not first or any(value != unknown for value in first.values()):
        return q
    if any(r.get("incident_path_refs") != {} or r.get("independent_candidate_verdicts") != first
           for r in rows):
        return q
    # No row-specific verdict, authority or path is dropped; this is a
    # rectangular table with exactly identical columns in every row.
    keep = [{k:v for k,v in row.items() if k not in ("independent_candidate_verdicts",
                                                      "incident_path_refs")} for row in rows]
    matrix = dict(rows=keep, mechanisms_at_each_location=sorted(first),
                  verdict_for_every_pair=unknown, incident_path_refs_at_each_location={})
    output = dict(q, location_comparison=dict(
        {k:v for k,v in comparison.items() if k != "rows"}, shared_unknown_matrix=matrix))
    return output if len(_bytes(output)) < len(_bytes(q)) else q


def unfold(question):
    """Exact round-trip for independent replay checks, not a model dependency."""
    comparison=question.get("location_comparison",{})
    matrix=comparison.get("shared_unknown_matrix")
    if matrix is None:
        return question
    common={cause:matrix["verdict_for_every_pair"] for cause in matrix["mechanisms_at_each_location"]}
    rows=[dict(r,independent_candidate_verdicts=common,
               incident_path_refs=matrix["incident_path_refs_at_each_location"]) for r in matrix["rows"]]
    return dict(question,location_comparison=dict(
        {k:v for k,v in comparison.items() if k!="shared_unknown_matrix"},rows=rows))


def repeated_scope_keys(questions, values, previous):
    """Compare complete presentation inputs, never a tool-count threshold."""
    from cdea_scope_comparison import scope_comparison
    current = {_bytes(scope_comparison(q,values)) for q in questions
               if q.get("goal") == "explain_network_scope_and_mechanism"}
    return current, current & previous


def render(question, repeated):
    return fold(question) if repeated and _bytes(question) in repeated else question
