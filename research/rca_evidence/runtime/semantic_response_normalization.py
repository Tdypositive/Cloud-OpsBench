"""Deterministic, label-free normalization of semantic shadow responses.

Preserve the frozen prompt and validator for historical evaluation.
Only presentation length and uniquely locatable exact whole-line excerpts
can be normalized. Never infer missing source coverage, change a verdict,
or promote a model judgment to native causal evidence.
"""
from copy import deepcopy

from performance_semantic_review import validate_response


def normalize_response(packet, response):
    checked=validate_response(packet,response)
    if checked is not None:
        return dict(checked,normalization_edits=[],normalization_scope="none")
    if not isinstance(packet,dict) or not isinstance(response,dict):
        return None
    files=response.get("files")
    if not isinstance(files,list):
        return None
    copy=deepcopy(response)
    edits=[]
    def bound_text(obj,key,limit,tag):
        value=obj.get(key)
        if isinstance(value,str) and len(value.strip())>limit:
            # Only a validation projection. The original complete response
            # remains in the shared model journal and is never rewritten.
            obj[key]=value.strip()[:limit]
            edits.append(tag)
    bound_text(copy,"rationale",300,"rationale_presentation_length")
    sources={s["ref"]:s for s in packet.get("sources",[])}
    locations=[]
    for row in copy["files"]:
        if not isinstance(row,dict):
            return None
        bound_text(row,"reason",160,"file_reason_presentation_length")
        ref=row.get("ref")
        if type(ref) is not int or ref not in sources or row.get("status")!="code_mechanism_indicated":
            continue
        quote=row.get("quote")
        start,end=row.get("line_start"),row.get("line_end")
        lines=sources[ref]["text"].splitlines()
        if (type(start) is not int or type(end) is not int or not 1<=start<=end<=len(lines)
                or not isinstance(quote,str) or not quote.strip()):
            continue
        if quote=="\n".join(lines[start-1:end]):
            continue
        width=len(quote.splitlines())
        matches=[i for i in range(len(lines)-width+1)
                 if "\n".join(lines[i:i+width])==quote]
        if len(matches)==1:
            row["line_start"]=matches[0]+1
            row["line_end"]=matches[0]+width
            edits.append("exact_unique_quote_relocated")
            locations.append({"ref":ref,"line_start":row["line_start"],"line_end":row["line_end"]})
    checked=validate_response(packet,copy)
    if checked is None or not edits:
        return None
    assert copy["verdict"]==response["verdict"]
    assert checked["native_acceptance_authorized"] is False
    return dict(checked,normalization_edits=sorted(set(edits)),
                relocated_source_locations=sorted(locations,key=lambda row:row["ref"]),
                normalization_scope="presentation_only_not_semantic_proof")


def normalize_code_response(packet, response):
    """Repair only excessive presentation length in the code comparator.

    Keep the original response in the journal. Never fill missing text,
    coerce types, adjust a source span, effect quotation or verdict.
    """
    from code_semantic_review import validate_response as validate
    checked=validate(packet,response)
    if checked is not None:
        return dict(checked,normalization_edits=[],normalization_scope="none")
    if not isinstance(packet,dict) or not isinstance(response,dict) or not isinstance(response.get("files"),list):
        return None
    copy=deepcopy(response)
    edits=[]
    def bound_text(obj,key,limit,tag):
        value=obj.get(key)
        if isinstance(value,str) and len(value.strip())>limit:
            obj[key]=value.strip()[:limit]
            edits.append(tag)
    bound_text(copy,"rationale",600,"rationale_presentation_length")
    for row in copy["files"]:
        if not isinstance(row,dict):
            return None
        bound_text(row,"reason",200,"file_reason_presentation_length")
    checked=validate(packet,copy)
    if checked is None or not edits:
        return None
    return dict(checked,normalization_edits=sorted(set(edits)),
                normalization_scope="presentation_only_not_semantic_proof")
