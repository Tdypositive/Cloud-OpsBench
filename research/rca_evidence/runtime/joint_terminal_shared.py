"""Reversible cross-packet text references for joint terminal review.

Only replace verbatim text already present under the same receipt identity.
Preserve all candidates, evidence IDs, scopes and original packet identities.
This prototype is not a native acceptance route.
"""
from copy import deepcopy
import json

import joint_terminal_review as original
from performance_semantic_review import digest

SCHEMA = "joint_incident_final_shared_v2"


def catalogue(incident):
    """Index the existing displayed receipts, never external observations."""
    sources = {}
    observations = {}
    for row in incident["source_context"]["sources"]:
        ref = row["ref"]
        lines = row["lines"]
        if (type(ref) is not int or ref in sources
                or not isinstance(lines, list)
                or any(not isinstance(x, list) or len(x) != 2
                       or type(x[0]) is not int or x[0] != i
                       or not isinstance(x[1], str)
                       for i, x in enumerate(lines, 1))):
            raise ValueError("Invalid source catalogue")
        sources[ref] = [x[1] for x in lines]
    for row in incident["observations"]:
        ref = row["ref"]
        if type(ref) is not int or ref in observations or not isinstance(row["observation"], str):
            raise ValueError("Invalid incident receipt")
        observations[ref] = row["observation"]
    return sources, observations


def reference(span, ref, sources, observations):
    """Only exact whole-receipt text or contiguous numbered source lines.

    No whitespace normalization, fuzzy matching, guessed line numbers or
    cross-receipt identity substitutions. Keep short literal spans when a
    reference would be longer or harder to interpret.
    """
    text = span.get("text")
    if type(ref) is not int or not isinstance(text, str) or len(text) < 80:
        return None
    if observations.get(ref) == text:
        return {"id":span["id"],"same_incident_receipt":ref}
    lines = sources.get(ref, [])
    width = len(text.split("\n"))
    matches = [i for i in range(len(lines)-width+1)
               if "\n".join(lines[i:i+width]) == text]
    if len(matches) == 1:
        return {"id":span["id"],"same_source_lines":{
            "ref":ref,"start":matches[0]+1,"end":matches[0]+width}}
    return None


def encode(v1):
    """Return the canonical projection of an already built v1 packet."""
    if (not isinstance(v1,dict) or v1.get("schema")!=original.SCHEMA
            or v1.get("packet_id")!=digest({k:v for k,v in v1.items() if k!="packet_id"})):
        return None
    sources, observations = catalogue(v1["incident"])
    body = deepcopy(v1["final_context"])
    count=0
    for row in body["observations"]:
        for i, span in enumerate(row["spans"]):
            replacement=reference(span,row.get("step"),sources,observations)
            if replacement is not None and len(json.dumps(replacement,ensure_ascii=False))<len(json.dumps(span,ensure_ascii=False)):
                row["spans"][i]=replacement
                count+=1
    projected={"schema":SCHEMA,"incident":deepcopy(v1["incident"]),
               "final_context":body,"original_packet_id":v1["packet_id"],
               "shared_span_count":count}
    return dict(projected,packet_id=digest(projected))


def decode(packet):
    """Recover the original packet exactly; reject noncanonical references."""
    try:
        if (not isinstance(packet,dict) or set(packet)!={"schema","incident","final_context",
                "original_packet_id","shared_span_count","packet_id"}
                or packet["schema"]!=SCHEMA or packet["packet_id"]!=digest({k:v for k,v in packet.items() if k!="packet_id"})):
            return None
        sources,observations=catalogue(packet["incident"])
        body=deepcopy(packet["final_context"])
        for row in body["observations"]:
            for i, span in enumerate(row["spans"]):
                if set(span)=={"id","same_incident_receipt"}:
                    ref=span["same_incident_receipt"]
                    if type(ref) is not int or ref!=row.get("step") or ref not in observations:
                        return None
                    row["spans"][i]={"id":span["id"],"text":observations[ref]}
                elif set(span)=={"id","same_source_lines"}:
                    pointer=span["same_source_lines"]
                    if not isinstance(pointer,dict) or set(pointer)!={"ref","start","end"}:
                        return None
                    ref,start,end=(pointer[k] for k in ("ref","start","end"))
                    if (any(type(x) is not int for x in (ref,start,end)) or ref!=row.get("step")
                            or ref not in sources or not 1<=start<=end<=len(sources[ref])):
                        return None
                    row["spans"][i]={"id":span["id"],"text":"\n".join(sources[ref][start-1:end])}
        v1={"schema":original.SCHEMA,"incident":deepcopy(packet["incident"]),"final_context":body}
        v1=dict(v1,packet_id=digest(v1))
        if v1["packet_id"]!=packet["original_packet_id"] or encode(v1)!=packet:
            return None
        return v1
    except (KeyError,TypeError,ValueError):
        return None


def prepare(incident,context):
    v1=original.prepare(incident,context)
    if v1 is None:
        return None
    try:
        packet=encode(v1)
        return packet if packet and decode(packet)==v1 else None
    except (KeyError,TypeError,ValueError):
        return None


def prompt(packet):
    v1=decode(packet)
    if v1 is None:
        raise ValueError("Invalid shared joint packet")
    instructions=original.prompt(v1).rsplit("\n",1)[0]
    return (instructions+"\nShared evidence references: same_incident_receipt means the full observation "
            "string under that ref in incident.observations. same_source_lines means the exact inclusive "
            "numbered lines under that ref in incident.source_context.sources, joined with newlines. "
            "Each final_context span keeps its own evidence ID, receipt, tool, arguments and scope. "
            "A same_text_as reference can refer to one of these spans. Resolve references before judging; "
            "cite the final_context evidence IDs in final.evidence_ids, not source or receipt refs. "
            "Copy the outer packet_id of this shared packet.\n"
            +json.dumps(packet,ensure_ascii=False,sort_keys=True,separators=(",",":")))


def validate(packet,response):
    v1=decode(packet)
    if (v1 is None or not isinstance(response,dict) or set(response)!={"packet_id","incident","final"}
            or response["packet_id"]!=packet["packet_id"]):
        return None
    # Only the transport identity is projected. Both model verdicts and
    # every evidence reference pass the unchanged original validator.
    checked=original.validate(v1,dict(response,packet_id=v1["packet_id"]))
    return None if checked is None else dict(checked,packet_id=packet["packet_id"],
                original_packet_id=v1["packet_id"])
