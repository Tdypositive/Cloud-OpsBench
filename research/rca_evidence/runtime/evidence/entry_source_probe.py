"""Shadow CDEA: scoped request -> entry RPC -> direct topology -> listed source.
No label access, service alias table, hidden source or causal promotion.
"""
import json
import re
from pathlib import PurePosixPath
from asrs_scheduling import check, observed_rows, same_read
from code_semantic_review import effect_context
from asrs_performance import performance_context
from incident_path_witness import directed_paths, request_rows
from performance_code_scope import listed_paths
from performance_context_sources import _summary, _unique, _TIMESTAMP, log_context
from source_continuation import route_terms


def terms(text):
    return set(re.findall(r"[a-z]{4,}",text.lower()))


def operations(raw,requests,*,require_specific=False):
    if log_context(raw,summary=True)["status"]!="positive_error_summary":
        return []
    results=[]
    for pattern in _summary(raw)["patterns"]:
        try:
            row=json.loads(_TIMESTAMP.sub("",pattern["sample"],count=1),object_pairs_hook=_unique)
        except (ValueError,RecursionError):
            continue
        if not isinstance(row,dict) or not isinstance(row.get("error"),str):
            continue
        levels=[row[k] for k in ("severity","level") if k in row]
        if not levels or any(not isinstance(x,str) or x.lower() not in
                             {"fatal","critical","error","warn","warning"} for x in levels):
            continue
        operation,sep,detail=row["error"].lower().partition(": rpc error:")
        if not sep or not terms(operation):
            continue
        if require_specific:
            code=re.search(r"\bcode\s*=\s*([a-z]+)\b",detail)
            if (not code or code[1] in {"canceled","cancelled","deadlineexceeded"}
                    or re.search(r"\b(?:cancelled|canceled|timed out|timeout|deadline exceeded)\b",detail)):
                continue
        for request in requests:
            if row.get("http.req.method")!=request["request_method"]:
                continue
            route=route_terms(request["url"],row.get("http.req.path"))
            if route is not None:
                results.append((terms(operation),route))
    return results


def select_target(paths,signals,affected):
    """Unique direct dependency only. Ambiguous matches stay unresolved."""
    direct={p[-1] for p in paths if len(p)==2}
    leads={}
    for op,route in signals:
        matches={app for app in direct if any(
            part.startswith(word) for part in re.split(r"[-.]",app) for word in op
            if word in route or app in affected)}
        if len(matches)>1:
            return None
        for app in matches:
            leads.setdefault(app,set()).update(op)
    return next(iter(leads.items())) if len(leads)==1 else None


def probe(ledger,*,policy="guarded"):
    rows=observed_rows(ledger)
    def prior(tool,args):
        attempts=[e for e in ledger.entries if e["tool"]==tool and e["args"]==args]
        if not attempts:
            return None,None
        ref,raw=same_read([(e["step"],text) for e,text in rows if e in attempts and not e.get("error")])
        if ref is None or any(e["status"]!="observed" or e.get("error") for e in attempts):
            return None,""
        return ref,raw

    def offer(tool,args,refs):
        item=check(tool,args,refs[-1],"Compare a possible downstream operation with the request symptom.",
                   "Static topology and lexical overlap do not prove execution or cause.")
        return dict(status="offer",offer=item,refs=refs)

    a,alerts=prior("GetAlerts",{})
    requests=request_rows(alerts) if a else []
    entries={r["entry_service"] for r in requests}
    if len(entries)!=1:
        return dict(status="no_unique_entry")
    entry,=entries
    if policy not in {"lexical","guarded","corroborated"}:
        raise ValueError("Unknown entry acquisition experiment")
    if policy!="lexical" and any(r["target"]=="app/"+entry and r.get("cpu_signal")
                                 for r in performance_context(ledger,observable=True)["rows"]):
        return dict(status="entry_pressure_unresolved",entry=entry)
    args=dict(namespace=ledger.namespace,service_name=entry)
    b,raw=prior("GetErrorLogs",args)
    if raw is None:
        return offer("GetErrorLogs",args,[a])
    signals=operations(raw,requests,require_specific=policy!="lexical")
    if not signals:
        return dict(status="no_matching_rpc_operation")
    args=dict(service_name=entry)
    c,raw=prior("GetServiceDependencies",args)
    if raw is None:
        return offer("GetServiceDependencies",args,[a,b])
    paths=directed_paths(raw,entry)
    affected={p[-1] for p in paths if len(p)==2 and any(
        e["source"]=="GetAlerts" and e["effect_eligible"]
        for e in effect_context(ledger,p[-1])["effects"])}
    target=select_target(paths,signals,affected)
    if not target:
        return dict(status="no_unique_direct_target")
    app,words=target
    if policy=="corroborated" and app not in affected:
        return dict(status="no_target_effect",entry=entry)
    args=dict(app_name=app)
    d,raw=prior("ListCodeFiles",args)
    if raw is None:
        return offer("ListCodeFiles",args,[a,b,c])
    files=listed_paths(raw,app)
    matched=[p for p in files or [] if terms(PurePosixPath(p).stem)&words]
    if len(matched)!=1:
        return dict(status="no_unique_listed_file",app=app)
    args=dict(app_name=app,file_path=matched[0])
    ref,source=prior("GetSourceCode",args)
    if source is None:
        return offer("GetSourceCode",args,[a,b,c,d])
    return dict(status="observed" if ref else "unverified",app=app,entry=entry,
                scope="competing_entry_and_downstream_hypotheses_only",
                target_effect=app in affected,operation_terms=sorted(words),source_ref=ref)
