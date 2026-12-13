"""Bounded update on already selected CDEA requests; no extra inference."""
import json
from semantic_fact_state import PROMPT_MARKER


def checkpoint(visible, previous):
    if not visible:
        return ""
    fresh = sorted(set(visible) - set(previous))
    keys = fresh[-6:] or sorted(visible)[-6:]
    tools = [[ref, visible[ref][0]["tool"]] for ref in keys]
    return (PROMPT_MARKER
        + 'Keep your normal Action and Action Input. Inside Thought, before Action, include one line. '
          'If no new grounded interpretation, write exactly this line:\nEvidence-Proposals: []\n Otherwise use one JSON row:\n'
          'Evidence-Proposals: [["<fault_object>","<root_cause>","M","supports",0,"<unique verbatim excerpt>","<brief interpretation>"]]\n'
          'Replace all placeholders and 0. B=object, M=mechanism, L=symptom link, X=competitor. '
          'Use supports or refutes. Recent [ref,tool]: '
        + json.dumps(tools, separators=(",",":"))
        + '. Allowed refs: ' + json.dumps(sorted(visible),separators=(",",":"))
        + '. Use only visible observations. Missing evidence is not refutation. '
          'Never add a call for this line or put it after Action Input.')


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
