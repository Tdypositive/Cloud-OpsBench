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
        + 'Your normal Action and Action Input take priority. Optionally, only for a material new interpretation, add one line Evidence-Proposals: inside Thought, before Action.\n'
          'If nothing material changed, omit the line (or Evidence-Proposals: []). Never put it after Action Input.\n'
          'Report at most one material interpretation. Example syntax only; replace ALL example values with actual observations:\n'
          'Evidence-Proposals: [{"object":"<fault_object>","mechanism":"<root_cause>","condition":"M","direction":"supports","interpretation":"<short explanation>","citations":[{"ref":0,"quote":"<verbatim unique excerpt>"}]}]\n'
          'condition must be ONE letter: B=object, M=mechanism, L=symptom link, X=competitor. '
          'direction must be supports or refutes. Put reasoning in interpretation, NEVER in condition. '
          'Use public fault_object and root_cause values when known. Allowed actual receipt refs: '
        + json.dumps(refs,separators=(",",":"))
        + '. Copy exact unique excerpts from those observations. Do not invent evidence or infer exclusion from absence. '
          'These are tentative claims, not verified findings. Keep normal Thought, Action and Action Input; do not add a tool or retry for this line.')


def extraction_due(ledger,visible,previous_refs):
    """Request optional claims only on material new visible observations.

    No proposal count, label, model-generated verdict, or retry trigger.
    Ordinary source coverage is not mechanism progress; a completed source
    batch is a useful point to ask for a tentative interpretation.
    """
    fresh=set(visible)-set(previous_refs)
    if not fresh:
        return False
    if not previous_refs:
        return True
    for a in ledger.actions:
        if a["ref"] not in fresh:
            continue
        effect=a["effect"]["outcome"]
        if effect in ("receipt_bound_key_verdict","receipt_bound_local_contrast",
                      "receipt_bound_object_verdict","receipt_bound_conflict",
                      "candidate_or_relation_change"):
            return True
        if effect in ("repeat","unavailable"):
            continue
        if any(ledger.state.get("sources",{}).get(app,{}).get("status")=="all_listed_sources_observed"
               for app in a["delta"].get("source_delta",[])):
            return True
    return False


class TentativeState:
    def __init__(self):
        self.proposals = {}

    def update(self, proposals):
        for p in proposals:
            self.proposals.setdefault(key(p),deepcopy(p))

    def project(self, entries, *, query_contract=None):
        # A changed observed receipt under the same request identity leaves
        # the earlier semantic interpretation in history but quarantines its
        # active edge. Different requests/hashes are not presumed independent.
        def query_key(tool,args):
            if query_contract is not None:
                q=query_contract.active_query(tool,args)
                if q is not None:
                    return key(q)
            return key([tool,args])
        def qualified(tool,args):
            return (query_contract is None or tool not in {"GetResources","DescribeResource"}
                    or query_contract.query(tool,args) is not None
                    or query_contract.legacy_node_empty_namespace(tool,args))
        hashes = {}
        by_ref = {}
        for e in entries:
            by_ref[e["step"]] = e
            if e["status"]=="observed" and not e.get("error") and qualified(e["tool"],e["args"]):
                hashes.setdefault(query_key(e["tool"],e["args"]),set()).add(e["observation_sha256"])
        active, quarantined, quotes = [], [], {}
        for p in self.proposals.values():
            invalid = False
            for c in p["citations"]:
                e=by_ref.get(c["ref"])
                ident=query_key(c["tool"],c["arguments"])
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
                q=(query_contract.active_query(c["tool"],c["arguments"])
                   if query_contract is not None else None)
                identity=key([q,c["observation_sha256"],c["start"],c["end"]] if q is not None
                             else [c["observation_sha256"],c["start"],c["end"]])
                record=quotes.setdefault(identity,dict(quote=c["quote"],sha256=c["observation_sha256"],
                    start=c["start"],end=c["end"],refs=[],status="literal_span_verified"))
                if c["ref"] not in record["refs"]:
                    record["refs"].append(c["ref"])
        return dict(policy=POLICY, F_citations=list(quotes.values()),
                    H_proposed=candidate_view(active), quarantined=quarantined,
                    active_proposals=len(active), historical_proposals=len(self.proposals),
                    decision_authority=False)
