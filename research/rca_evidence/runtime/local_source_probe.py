"""Shadow-only acquisition leads. No identity, causal or stopping verdict."""
from collections import defaultdict
import re
from asrs_performance import performance_context
from asrs_scheduling import same_read, observed_rows
from code_semantic_review import scoped_service_alerts, filesystem_write_effect
from incident_path_witness import request_rows
from performance_code_scope import listed_paths
from observation_helpers import decode_log


def leads(ledger):
    ref,raw=same_read([(e["step"],v) for e,v in observed_rows(ledger)
                       if e["tool"]=="GetAlerts" and not e["args"] and not e.get("error")])
    if not ref:
        return {}
    entries={r["entry_service"] for r in request_rows(raw)}
    results={}
    if len(entries)==1:
        results["entry"]=next(iter(entries))
    strong=defaultdict(set)
    latency=set()
    names={r["target"][4:] for r in performance_context(ledger,observable=True)["rows"]
           if r["target"].startswith("app/")}
    for name in sorted(names):
        scoped=scoped_service_alerts(raw,name)
        if not scoped or len(scoped["rows"])!=1:
            continue
        original,row=scoped["rows"][0]
        if row.get("cpu_signal",{}).get("latency_increases"):
            strong[name].add("cpu_latency")
        if any(filesystem_write_effect(line) for line in original["evidence"]):
            strong[name].add("write_surge")
        if "service_latency" in row["categories"]:
            latency.add(name)
    if len(strong)==1:
        app=next(iter(strong))
        results.update(resource=app,signals=sorted(strong[app]))
    if len(latency)==1:
        results["latency"]=next(iter(latency))
    results["alert_ref"]=ref
    return results


def request_file(raw,app):
    """Unique documented request-processing role. Reject ties and malformed listings."""
    paths=listed_paths(raw,app)
    if not paths:
        return None
    matches=[]
    for item in decode_log(raw)["files"]:
        d=item.get("description")
        if not isinstance(d,str):
            continue
        if re.search(r"\b(?:request handlers?|rpc handlers?|core workflow|business (?:api|logic))\b",d,re.I):
            matches.append(item["path"])
    return matches[0] if len(matches)==1 else None
