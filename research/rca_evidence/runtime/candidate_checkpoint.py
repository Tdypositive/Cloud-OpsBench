"""Bounded update on already selected CDEA requests; no extra inference."""
from evidence_span_handles import menu_line, offer_spans
from semantic_fact_state import PROMPT_MARKER


def checkpoint(visible, previous, spans=None):
    spans=offer_spans(visible,previous) if spans is None else spans
    if not spans:
        return ""
    return (PROMPT_MARKER
        + 'Keep your normal Action and Action Input. Before Action, in Thought, return one optional interpretation, or:\n'
          'Evidence-Proposals: []\n'
          'For a new interpretation, use one JSON row with object, mechanism, condition, direction, evidence ID, and interpretation:\n'
          'Evidence-Proposals: [["<fault_object>","<root_cause>","M","supports","<ID from menu>","<brief interpretation>"]]\n'
          'Copy an ID from the menu exactly. Do not copy the excerpt or use a receipt number. '
          'B=object, M=mechanism, L=symptom link, X=competitor; use supports or refutes. '
          'An excerpt is a pointer, not verification. Missing evidence is not refutation. '
          'Never add a call for this line or put it after Action Input.\n'
        + menu_line(spans))


def comparison(state):
    """Only active mapped claims with independent verdicts. Never resolve ties by count."""
    rows = []
    for claim in state.get("semantic", {}).get("H_proposed", {}).values():
        key = claim.get("canonical_identity")
        if claim.get("canonical_status") != "mapped" or key not in state["V"]:
            continue
        if any(state["V"][key].get(c) in ("conflict","refuted") for c in "BML"):
            continue
        # Do not treat model citations as independent proof.
        edges = set()
        for edge in claim["edges"]:
            for c in edge["citations"]:
                edges.add((edge["condition"], edge["direction"], c["ref"]))
        if not edges:
            continue
        rows.append(dict(candidate=key, independent=state["V"][key],
                         tentative=sorted(edges)[:4], omitted=max(0,len(edges)-4)))
    if len({r["candidate"] for r in rows}) < 2:
        return None
    return dict(rows=sorted(rows,key=lambda r:r["candidate"])[:4], omitted=max(0,len(rows)-4),
                task="Compare the leading explanations against the same symptoms. "
                     "Which observation distinguishes them? Separate location from cause. "
                     "Tentative rows [condition,direction,ref] are unverified. "
                     "Preserve uncertainty if no distinguishing evidence exists. Order is alphabetical.")
