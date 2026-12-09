"""Label-free local quotation verification, separate from global assessments.

A missing assessment of an observed file is not a missing native observation.
Never imply that a verified quotation was executed or caused the incident.
"""
from collections import Counter
from performance_semantic_review import digest, ASSESSMENTS


def inspect_partial(packet, response):
    """Return exact local quotation locations only, never an accepted verdict."""
    if not isinstance(packet,dict) or not isinstance(response,dict):
        return None
    if (packet.get("packet_id")!=digest({k:v for k,v in packet.items() if k!="packet_id"})
            or response.get("packet_id")!=packet["packet_id"]
            or type(response.get("signal_ref")) is not int
            or response["signal_ref"]!=packet["signal"]["ref"]
            or not isinstance(response.get("files"),list)):
        return None
    expected={s["ref"]:s for s in packet["sources"]}
    rows=response["files"]
    # A duplicated receipt may carry conflicting content. Do not select one.
    refs=Counter(r["ref"] for r in rows if isinstance(r,dict) and type(r.get("ref")) is int)
    seen=set()
    indications=[]
    issues=Counter()
    for row in rows:
        if (not isinstance(row,dict) or set(row)!={"ref","status","line_start","line_end","quote","reason"}
                or type(row["ref"]) is not int or row["ref"] not in expected or refs[row["ref"]]!=1
                or not isinstance(row["status"],str) or row["status"] not in ASSESSMENTS
                or not isinstance(row["reason"],str) or not row["reason"].strip()):
            issues["invalid_or_ambiguous_file_assessment"]+=1
            continue
        ref=row["ref"]
        start,end,quote=row["line_start"],row["line_end"],row["quote"]
        if row["status"]!="code_mechanism_indicated":
            if any(v is not None for v in (start,end,quote)):
                issues["invalid_nonindication_location"]+=1
                continue
            seen.add(ref)
            continue
        lines=expected[ref]["text"].splitlines()
        if (type(start) is not int or type(end) is not int or not 1<=start<=end<=len(lines)
                or not isinstance(quote,str) or not quote.strip()):
            issues["invalid_code_location"]+=1
            continue
        if quote!="\n".join(lines[start-1:end]):
            width=len(quote.splitlines())
            matches=[i for i in range(len(lines)-width+1)
                     if "\n".join(lines[i:i+width])==quote]
            if len(matches)!=1:
                issues["no_unique_exact_quote"]+=1
                continue
            start,end=matches[0]+1,matches[0]+width
        seen.add(ref)
        indications.append({"ref":ref,"line_start":start,"line_end":end})
    verdict=response.get("verdict")
    return {"scope":"local_source_indication_not_execution_or_causal_proof",
            "source_count":len(expected),"valid_file_count":len(seen),
            "valid_file_refs":sorted(seen),"unreviewed_source_refs":sorted(set(expected)-seen),
            "unreviewed_source_count":len(set(expected)-seen),
            "code_indications":sorted(indications,key=lambda x:x["ref"]),
            "issues":dict(issues),
            "resource_claim_conflicts_with_local_indication":verdict=="resource_pressure_more_supported" and bool(indications),
            "review_gap":"missing_or_invalid_file_assessment" if set(expected)-seen else None,
            "source_read_gap":False,
            "native_acceptance_authorized":False}

