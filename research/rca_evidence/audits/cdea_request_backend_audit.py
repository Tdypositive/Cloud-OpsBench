"""Offline observability audit. Output counts only, never log excerpts or IDs."""
from hashlib import sha256
import json
from pathlib import Path
import re

from incident_path_witness import request_rows
from observation_helpers import named,resource_type

KEYS={"request_id":"request","requestid":"request","x-request-id":"request",
      "trace_id":"trace","traceid":"trace","oteltraceid":"trace"}
POD=("pod","pod_name","k8s.pod.name")
NS=("namespace","pod_namespace","k8s.namespace.name")
MARKER=re.compile(r"(?i)\b(?:request[_-]?id|trace[_-]?id|x-request-id)\b")
IDENT=re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{11,127}")
RESOURCE=re.compile(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?")
MAX_BYTES=20_000_000


def data(path):
    if path.is_file() and path.stat().st_size<=MAX_BYTES:
        return json.loads(path.read_text())
    return None


def walk(value,depth=0):
    if depth>12:
        return
    if isinstance(value,dict):
        yield value
        for row in value.values():
            yield from walk(row,depth+1)
    elif isinstance(value,list):
        for row in value:
            yield from walk(row,depth+1)
    elif isinstance(value,str) and len(value)<=MAX_BYTES:
        # Structured JSON text in log entries is still a record. Do not
        # turn arbitrary plain-text substrings into a correlation identity.
        for line in [value] if "\n" not in value else [value,*value.splitlines()]:
            if line.lstrip().startswith(("{","[")):
                try:
                    parsed=json.loads(line)
                except (ValueError,RecursionError):
                    continue
                yield from walk(parsed,depth+1)
                if line==value:
                    break


def ids(row):
    return {(KEYS[k.lower()],v) for k,v in row.items()
            if k.lower() in KEYS and isinstance(v,str) and IDENT.fullmatch(v)}


def identity(row,fields):
    values={row[k] for k in fields if isinstance(row.get(k),str) and RESOURCE.fullmatch(row[k])}
    return next(iter(values)) if len(values)==1 else None


def failed_requests(alert):
    if not isinstance(alert,(str,dict)):
        return []
    return request_rows(alert if isinstance(alert,str) else json.dumps(alert))


def summarize(alerts,logs,bound):
    failures=[r for alert in alerts for r in failed_requests(alert)]
    failed_ids={i for r in failures for field in walk(r["raw_error"]) for i in ids(field)}
    identifiers=set()
    identified_pods=set()
    exact_pod_matches=set()
    structured_records=0
    for record in walk(logs):
        candidates=ids(record)
        if not candidates:
            continue
        structured_records+=1
        identifiers.update(candidates)
        pod,namespace=identity(record,POD),identity(record,NS)
        if not pod or not namespace:
            continue
        identified_pods.update(candidates)
        if (namespace,pod) in bound:
            exact_pod_matches.update(candidates & failed_ids)
    return dict(request_failure_rows=len(failures),
                failure_rows_with_id_text_marker=sum(bool(MARKER.search(r["raw_error"])) for r in failures),
                structured_failure_ids=len(failed_ids),
                structured_log_records_with_id=structured_records,
                log_ids_explicitly_naming_a_namespaced_pod=len(identified_pods),
                shared_structured_failure_and_log_ids=len(failed_ids & identifiers),
                shared_ids_with_independently_observed_pod=len(exact_pod_matches))


def observed(arm):
    ledger=data(arm/"ledger.json")
    payload=data(arm/"observations.json")
    alerts,logs,pods=[],[],set()
    tools={"GetAlerts":0,"GetErrorLogs":0,"GetRecentLogs":0}
    for row,observation in zip(ledger,payload,strict=True):
        raw=observation["observation"] or ""
        assert row["step"]==observation["step"]
        assert sha256(raw.encode()).hexdigest()==row["observation_sha256"]
        if row["status"]!="observed" or row.get("error"):
            continue
        tool,args=row["tool"],row["args"]
        if tool in tools:
            tools[tool]+=1
        if tool=="GetAlerts":
            alerts.append(raw)
        elif tool in ("GetErrorLogs","GetRecentLogs"):
            logs.append(raw)
        elif tool=="DescribeResource" and resource_type(args)=="pods":
            ns,pod=args.get("namespace"),args.get("name")
            if isinstance(ns,str) and isinstance(pod,str) and named(raw,ns,pod):
                pods.add((ns,pod))
    return dict(**summarize(alerts,logs,pods),**{"tool_receipts":tools,"observed_named_pods":len(pods)}),pods


def audit(runs,repo):
    """Read only nominated historic arms and corresponding captured logs."""
    plan=data(runs/"plan.json")
    out=[]
    for row in plan["assignments"]:
        case=row["case"]
        root=(repo/"benchmark").resolve()
        capture=(root/case).resolve()
        assert capture.is_relative_to(root)
        obs,pods=observed(runs/case/"native_cdea")
        logs=data(capture/"raw_data"/"logs.json")
        cache=data(capture/"tool_cache.json")
        if cache is None or logs is None:
            capture_scan=dict(status="capture_unavailable_or_exceeds_read_limit")
        else:
            capture_scan=dict(status="captured_inputs_scanned_not_agent_observations",
                **summarize([cache.get("GetAlerts:{}")],logs,pods))
        out.append(dict(case=case,observed_receipts=obs,capture_only=capture_scan))
    print("REQUEST_PUBLIC "+json.dumps(dict(cases=out,provider_calls=0,labels_read=0,
        scope="exact_structured_ids_only_not_execution_proof")),flush=True)


if __name__=="__main__":
    import sys
    from paired_cdea_forensic import privacy_guard
    privacy_guard(blind=True)
    audit(Path(sys.argv[1]),Path(sys.argv[2]))
