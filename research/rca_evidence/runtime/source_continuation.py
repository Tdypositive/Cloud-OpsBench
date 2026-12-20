"""Continue an initiated file comparison despite a separate entry error.

All evidence is local to the current ledger. A lexical overlap is only a
read lead. It never binds a target, a request path or a causal condition.
"""
import json
import re
from pathlib import PurePosixPath
from asrs_scheduling import observed_rows, same_read
from code_semantic_review import effect_context
from incident_path_witness import request_rows
from performance_code_scope import ledger_source_scope, listed_paths
from performance_context_sources import _summary, _unique, _TIMESTAMP, log_context


def route_terms(template, path):
    if not isinstance(path,str) or not path.startswith("/") or not template.startswith("/"):
        return None
    parts=template.split("/")
    actual=path.split("/")
    if len(parts)!=len(actual):
        return None
    terms=set()
    for expected,observed in zip(parts,actual):
        if re.fullmatch(r"\{[\w-]+\}",expected):
            if observed in {".",".."} or not re.fullmatch(r"[\w.-]+",observed):
                return None
        elif expected!=observed:
            return None
        else:
            terms.update(re.findall("[a-z]{4,}",expected.lower()))
    return terms


def continuation(ledger,app,local):
    scope=ledger_source_scope(ledger,app)
    if scope["status"]!="partial_listed_sources_observed":
        return None
    rows=[(e,raw) for e,raw in observed_rows(ledger) if not e.get("error")]
    native=[e for e,_ in rows if e["step"]>0 and e["step"] in scope["source_refs"]]
    if not native:
        return None
    effect=effect_context(ledger,app)
    if effect["status"]=="conflicting_effect_observations":
        return None
    same_app=any(v["source"]=="GetAlerts" and v["effect_eligible"] for v in effect["effects"])
    _,alerts=same_read([(e["step"],raw) for e,raw in rows if e["tool"]=="GetAlerts" and not e["args"]])
    if not alerts:
        return None
    paths=listed_paths(ledger.raw(scope["listing_refs"][-1]),app)
    seen={e["args"]["file_path"] for e,_ in rows if e["step"] in scope["source_refs"]}
    missing={path:set(re.findall("[a-z]{4,}",PurePosixPath(path).stem.lower()))
             for path in paths or [] if path not in seen}
    matched=set()
    if not missing:
        return None
    for req in request_rows(alerts):
        entry=req["entry_service"]
        if entry not in local or entry==app:
            continue
        _,raw=same_read([(e["step"],r) for e,r in rows if e["tool"]=="GetErrorLogs"
                         and e["args"]==dict(namespace=ledger.namespace,service_name=entry)])
        if not raw or log_context(raw,summary=True)["status"]!="positive_error_summary":
            continue
        for pattern in _summary(raw)["patterns"]:
            try:
                data=json.loads(_TIMESTAMP.sub("",pattern["sample"],count=1),object_pairs_hook=_unique)
            except (ValueError,RecursionError):
                continue
            if not isinstance(data,dict) or data.get("http.req.method")!=req["request_method"]:
                continue
            if any(not isinstance(data[k],str) or data[k].lower() not in {"error","critical","fatal","warning","warn"}
                   for k in ("level","severity") if k in data):
                continue
            err=data.get("error")
            if not isinstance(err,str):
                continue
            operation,sep,_=err.lower().partition(": rpc error:")
            if not sep:
                continue
            route=route_terms(req["url"],data.get("http.req.path"))
            if route is None:
                continue
            terms=set(re.findall("[a-z]{4,}",operation))
            for path,words in missing.items():
                overlap=words & terms
                if overlap and (same_app or overlap & route):
                    matched.add(path)
    return matched or None
