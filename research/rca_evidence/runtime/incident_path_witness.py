"""Bound request failures to displayed directed topology, not execution.

The original topology tool displays a service header, upstream summary and
a downstream tree. Validate the downstream tree only; do not infer reverse
edges from name co-occurrence or treat the topology as a request trace.
"""
from hashlib import sha256
import re

from code_semantic_review import request_error_summary
from observation_helpers import decode_log
from performance_context_sources import dependency_context

_NAME=r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?"
_BRANCH=re.compile(r"^((?:│   |    )*)(?:├──|└──)\s+("+_NAME+r")\s*$")

def directed_paths(raw,root):
    if dependency_context(raw,root)!="displayed_downstream":
        return []
    lines=raw.strip().splitlines()
    stack=[root]
    paths=[]
    seen=set()
    # Only accept verified whole-tree syntax, not partial arbitrary matches.
    for line in lines[4:]:
        match=_BRANCH.fullmatch(line)
        if match is None:
            return []
        depth=len(match[1])//4+1
        if depth>len(stack):
            return []
        parent=stack[:depth]
        child=match[2]
        if child in parent:
            return []
        path=tuple(parent+[child])
        if path in seen:
            return []
        seen.add(path)
        paths.append(path)
        stack=list(path)
    return paths

def request_rows(raw):
    data=decode_log(raw)
    if (not isinstance(data,dict) or data.get("status")!="has_anomalies"
            or not isinstance(data.get("alerts"),list)
            or type(data.get("alert_count")) is not int
            or data["alert_count"]!=len(data["alerts"])):
        return []
    return [row for row in data["alerts"] if isinstance(row,dict)
            and request_error_summary(row) and re.fullmatch(_NAME,row["entry_service"])]

def witnesses(observations,target):
    """Exact request row + directed topology. No model or tool call."""
    if not isinstance(target,str) or not re.fullmatch(_NAME,target):
        return []
    groups={}
    for row in observations:
        if not isinstance(row,dict) or row.get("tool") not in {"GetAlerts","GetServiceDependencies"}:
            continue
        raw=row.get("observation")
        args=row.get("arguments")
        if (type(row.get("ref")) is not int or not isinstance(args,dict)
                or not isinstance(raw,str) or sha256(raw.encode()).hexdigest()!=row.get("observation_sha256")):
            return []
        if row["tool"]=="GetAlerts" and args=={}:
            key=("alerts",None)
        elif row["tool"]=="GetServiceDependencies" and isinstance(args.get("service_name"),str):
            key=("dependency",args["service_name"])
        else:
            continue
        groups.setdefault(key,[]).append(row)
    if any(len({r["observation_sha256"] for r in rows})!=1 for rows in groups.values()):
        return []
    alerts=groups.get(("alerts",None),[])
    if not alerts:
        return []
    alert=alerts[-1]
    out=[]
    for request in request_rows(alert["observation"]):
        entry=request["entry_service"]
        if entry==target:
            continue # Local association is a separate decision route.
        topo=groups.get(("dependency",entry),[])
        if not topo:
            continue
        row=topo[-1]
        for path in directed_paths(row["observation"],entry):
            if path[-1]!=target:
                continue
            # Request error text is anchored to this exact alert row;
            # the reference records the displayed topology, not a live call.
            out.append({"incident_ref":alert["ref"],"dependency_ref":row["ref"],
                        "entry":entry,"target":target,"path":list(path),
                        "request_error":request["raw_error"],
                        "scope":"displayed_request_error_and_possible_call_path_not_execution"})
    return out

def cites_witness(observations,target,citations):
    """Require the actual request error plus an exact target-bearing tree line.

    The semantic reviewer must still reason about the concrete mechanism
    and reject ambiguity. A structurally matched witness is not sufficiency.
    """
    for w in witnesses(observations,target):
        incident=[c for c in citations if c["role"]=="incident" and c["ref"]==w["incident_ref"]]
        linkage=[c for c in citations if c["role"]=="linkage" and c["ref"]==w["dependency_ref"]]
        # The raw_error can be long; require a meaningful exact excerpt
        # rather than generic service names or ordinary topology.
        if not any(len(c["quote"].strip())>=min(12,len(w["request_error"].strip()))
                   and c["quote"] in w["request_error"] for c in incident):
            continue
        for c in linkage:
            line=c["quote"].rstrip()
            match=_BRANCH.fullmatch(line)
            if match and match[2]==target:
                return True
    return False
