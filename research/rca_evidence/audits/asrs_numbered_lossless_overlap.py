"""Offline-only exact substring experiment for numbered ASRS context.

Each evidence ID stays attached to its original tool/receipt metadata.
Same-text and substring references can only point backward. Interpretability
by a model is untested even if the deterministic reconstruction succeeds.
"""
from copy import deepcopy
import json
from focused_numbered_review import SCHEMA,expand_observations


def size(value):
    return len(json.dumps(value,ensure_ascii=False,separators=(",",":")).encode())


def unpack(body):
    if not isinstance(body,dict) or body.get("schema")!=SCHEMA:
        raise ValueError("Unsupported context")
    result=deepcopy(body)
    earlier={}
    for row in result["observations"]:
        step=row["step"]
        rebuilt=[]
        for s in row["spans"]:
            identity=s["id"]
            if not isinstance(identity,str) or not identity or identity in earlier:
                raise ValueError("Unbound or duplicate evidence ID")
            keys=set(s)
            if keys=={"id","text"}:
                text=s["text"]
            elif keys=={"id","same_text_as"}:
                text,_,_=earlier[s["same_text_as"]]
            elif keys=={"id","same_text_slice"}:
                q=s["same_text_slice"]
                if not isinstance(q,list) or len(q)!=3 or not isinstance(q[0],str):
                    raise ValueError("Malformed slice")
                parent,start,end=q
                base,parent_step,parent_tool=earlier[parent]
                if (parent_step!=step or parent_tool!=row["tool"] or
                    type(start) is not int or type(end) is not int or not 0<=start<end<=len(base)):
                    raise ValueError("Slice crosses its observation or scope")
                text=base[start:end]
            else:
                raise ValueError("Unknown evidence structure")
            if not isinstance(text,str):
                raise ValueError("Evidence text must be a string")
            earlier[identity]=(text,step,row["tool"])
            rebuilt.append({"id":identity,"text":text})
        row["spans"]=rebuilt
    return result


def trial(body):
    if not isinstance(body,dict) or body.get("schema")!=SCHEMA:
        raise ValueError("Unsupported numbered review")
    original=deepcopy(body)
    expected={**body,"observations":expand_observations(body)}
    for row,full in zip(original["observations"],expected["observations"],strict=True):
        prior=[]
        new=[]
        for span,expanded in zip(row["spans"],full["spans"],strict=True):
            quote=expanded["text"]
            choice=span
            if "text" in span and quote:
                for refer,txt in prior:
                    if quote==txt:
                        continue
                    a=txt.find(quote)
                    if a<0:
                        continue
                    candidate={"id":span["id"],"same_text_slice":[refer,a,a+len(quote)]}
                    if size(candidate)<size(choice):
                        choice=candidate
            prior.append((span["id"],quote))
            new.append(choice)
        row["spans"]=new
    if unpack(original)!=expected:
        raise ValueError("No exact observation reconstruction")
    before,after=size(body),size(original)
    return original,dict(original_context_bytes=before,shadow_context_bytes=after,
                         byte_delta=before-after,slice_aliases=sum(
                             "same_text_slice" in s for o in original["observations"] for s in o["spans"]),
                         evidence_ids_preserved=True,whole_context_round_trip=True,
                         provider_prompt_modified=False,token_savings_verified=False)
