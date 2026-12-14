"""Classify the residual evidence in a candidate-specific ASRS review.

Shadow-only. Exact context coverage is not a relevance or acceptance
decision. A later reduced-context review must be separately designed and
validated; this code does not edit either model prompt.
"""
import re

from focused_numbered_review import SCHEMA,expand_observations
from code_semantic_review import digest

SCOPE="review_context_partition_not_verdict"
REF=lambda x:type(x) is int and x!=0
TOKEN=re.compile(r"[a-f0-9]{64}")


def classify(prior,numbered):
    """Partition exact annotated spans by same-receipt text coverage.

    Candidate-blind comparison scopes may link a receipt purely by a
    numeric handle without sharing any quoted bytes. Such a reference
    never covers a numbered span. Equal text drawn from another receipt
    never covers it either. Unknown schemas and malformed identities
    fail closed rather than declaring an empty residual.
    """
    blocked=lambda why:dict(status=why,scope=SCOPE,acceptance_authorized=False)
    if not isinstance(prior,dict) or not isinstance(numbered,dict):
        return blocked("unbound_packet")
    if prior.get("schema")!="code_comparison_v2" or numbered.get("schema")!=SCHEMA:
        return blocked("unsupported_packet_schema")
    pid=prior.get("packet_id")
    if not isinstance(pid,str) or TOKEN.fullmatch(pid) is None or pid!=digest({k:v for k,v in prior.items() if k!="packet_id"}):
        return blocked("comparison_packet_hash_mismatch")
    sources,effects=prior.get("sources"),prior.get("effects")
    if not all(isinstance(x,list) for x in (sources,effects,numbered.get("observations"),numbered.get("candidates"))) or not sources:
        return blocked("malformed_context")
    contexts={}
    for f in sources:
        if not isinstance(f,dict) or not REF(f.get("ref")) or f["ref"] in contexts:
            return blocked("malformed_source_scope")
        lines=f.get("lines")
        if (not isinstance(lines,list) or not lines or
                any(not isinstance(q,list) or len(q)!=2 or type(q[0]) is not int or q[0]!=i or
                    not isinstance(q[1],str) for i,q in enumerate(lines,1))):
            return blocked("malformed_source_coordinates")
        contexts[f["ref"]]=["\n".join(q[1] for q in lines)]
    for e in effects:
        if not isinstance(e,dict) or not REF(e.get("ref")) or not isinstance(e.get("text"),str):
            return blocked("malformed_effect_scope")
        contexts.setdefault(e["ref"],[]).append(e["text"])
    raw_binding=prior.get("binding_refs")
    raw_listings=prior.get("listing_refs")
    if not all(isinstance(rs,list) and all(REF(x) for x in rs) for rs in (raw_binding,raw_listings)):
        return blocked("malformed_reference_scope")
    handles=set(raw_binding+raw_listings)
    ids=set()
    if (not numbered["candidates"] or any(not isinstance(x,dict) or not isinstance(x.get("id"),str)
            for x in numbered["candidates"])):
        return blocked("malformed_candidate_catalogue")
    for r in numbered["candidates"]:
        if not r["id"] or r["id"] in ids:
            return blocked("malformed_candidate_catalogue")
        ids.add(r["id"])
    if not isinstance(numbered.get("lead"),str) or numbered["lead"] not in ids:
        return blocked("malformed_candidate_catalogue")
    try:
        expanded=expand_observations(numbered)
        if any(not isinstance(o,dict) or not REF(o.get("step")) or not isinstance(o.get("tool"),str)
               for o in expanded):
            return blocked("malformed_observation_scope")
        steps=[o["step"] for o in expanded]
        if len(steps)!=len(set(steps)):
            return blocked("ambiguous_numbered_receipt")
    except (ValueError,KeyError,TypeError):
        return blocked("malformed_evidence_spans")
    spans=[]
    for o in expanded:
        if o.get("status")!="observed":
            continue
        ref=o["step"]
        for part in o["spans"]:
            q=part["text"]
            if not isinstance(part.get("id"),str) or not part["id"] or not q.strip():
                return blocked("malformed_evidence_spans")
            exact=any(q in content for content in contexts.get(ref,[]))
            status=("covered_same_receipt_text" if exact else
                    "additional_text_of_known_receipt" if ref in contexts or ref in handles else
                    "additional_receipt")
            spans.append(dict(id=part["id"],ref=ref,tool=o["tool"],coverage=status))
    if not spans:
        return blocked("no_observed_numbered_spans")
    return dict(status="partitioned",scope=SCOPE,acceptance_authorized=False,
                numbered_lead=numbered["lead"],numbered_candidates=len(ids),rows=spans,
                residual_ids=[r["id"] for r in spans if r["coverage"]!="covered_same_receipt_text"])
