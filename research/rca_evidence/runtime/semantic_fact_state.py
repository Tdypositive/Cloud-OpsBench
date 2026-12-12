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
    # An example makes the enum fields explicit. The placeholder data is
    # syntax only, not an offered diagnosis or a permitted citation.
    refs = sorted(visible)
    return (PROMPT_MARKER
        + 'At the end of Thought, before Action, write exactly one line Evidence-Proposals: followed by a JSON array.\n'
          'If there is no new evidence-based interpretation, write Evidence-Proposals: []\n'
          'Otherwise report one new or changed interpretation (at most two). Example syntax only; replace ALL example values with actual observations:\n'
          'Evidence-Proposals: [{"object":"<fault_object>","mechanism":"<root_cause>","condition":"M","direction":"supports","interpretation":"<short explanation>","citations":[{"ref":0,"quote":"<verbatim unique excerpt>"}]}]\n'
          'condition must be ONE letter: B=object, M=mechanism, L=symptom link, X=competitor. '
          'direction must be supports or refutes. Put reasoning in interpretation, NEVER in condition. '
          'Use public fault_object and root_cause values when known. Allowed actual receipt refs: '
        + json.dumps(refs,separators=(",",":"))
        + '. Copy exact unique excerpts from those observations. Do not invent evidence or infer exclusion from absence. '
          'These are tentative claims, not verified findings. Keep normal Thought, Action and Action Input; do not add a tool or retry for this line.')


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
