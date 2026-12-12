"""Tentative semantic projection within the seven-component diagnostic state.

Exact cited text is observed; its interpretation is proposed, not certified.
This layer has no decision authority and never overwrites verified F/H/Q/V.
"""
from copy import deepcopy
import json
from semantic_fact_proposals import candidate_view

PROMPT_MARKER = "\n\n## Optional evidence extraction\n"
POLICY = "semantic_tentative_state_v1"


def key(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def extraction_prompt(visible):
    if not visible:
        return ""
    # No additional observations or generated claims are introduced here.
    refs = sorted(visible)
    return (PROMPT_MARKER
        + "If you identified a material new or contradictory evidence-based interpretation, optionally include "
          "one single-line Evidence-Proposals: JSON array inside Thought, before Action. "
          "Each item has object, mechanism, interpretation, condition (B=object, M=mechanism, "
          "L=symptom link, X=competitor), direction (supports/refutes), citations "
          "([{\"ref\": integer, \"quote\": \"exact unique verbatim text from that observation\"}]). "
          "Use only actual Step numbers or automatic receipt refs listed here: "
        + json.dumps(refs,separators=(",",":"))
        + ". Use the exact public fault_object and root_cause values from the existing diagnosis contract when applicable; "
          "otherwise keep the interpretation tentative. Prefer at most two material items; omit if none. "
          "Interpretations are tentative, not verified facts. "
          "Never invent quotes, claim an absent observation excludes a cause, or change the Action/Action Input format.")


class TentativeState:
    def __init__(self):
        self.proposals = {}

    def update(self, proposals):
        for p in proposals:
            self.proposals.setdefault(key(p),deepcopy(p))

    def project(self, entries):
        # A changed observed receipt under the same request identity leaves
        # the earlier semantic interpretation in history but quarantines its
        # active edge. Different requests/hashes are not presumed independent.
        hashes = {}
        by_ref = {}
        for e in entries:
            by_ref[e["step"]] = e
            if e["status"]=="observed" and not e.get("error"):
                hashes.setdefault(key([e["tool"],e["args"]]),set()).add(e["observation_sha256"])
        active, quarantined, quotes = [], [], {}
        for p in self.proposals.values():
            invalid = False
            for c in p["citations"]:
                e=by_ref.get(c["ref"])
                ident=key([c["tool"],c["arguments"]])
                if (e is None or e["status"]!="observed" or e.get("error")
                        or e["tool"]!=c["tool"] or e["args"]!=c["arguments"]
                        or e["observation_sha256"]!=c["observation_sha256"]
                        or len(hashes.get(ident,set()))!=1):
                    invalid=True
            if invalid:
                quarantined.append(dict(p,quarantine_reason="source_changed_or_unavailable"))
                continue
            active.append(p)
            for c in p["citations"]:
                # Distinguish cited literal observations from claimed semantics.
                identity=key([c["observation_sha256"],c["start"],c["end"]])
                record=quotes.setdefault(identity,dict(quote=c["quote"],sha256=c["observation_sha256"],
                    start=c["start"],end=c["end"],refs=[],status="literal_span_verified"))
                if c["ref"] not in record["refs"]:
                    record["refs"].append(c["ref"])
        return dict(policy=POLICY, F_citations=list(quotes.values()),
                    H_proposed=candidate_view(active), quarantined=quarantined,
                    active_proposals=len(active), historical_proposals=len(self.proposals),
                    decision_authority=False)
