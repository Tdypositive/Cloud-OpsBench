"""Deterministic parsing and numeric gates for selected rule families.

The returned fields are observations, not attribution. Semantic review still
establishes applicability, exact object relationships and incident time.
"""
import re
from decimal import Decimal, DecimalException
from fact_comparison import compare_number

QUOTA_DIMENSIONS={
 "namespace_cpu_quota_exceeded":{"cpu","requests.cpu","limits.cpu"},
 "namespace_memory_quota_exceeded":{"memory","requests.memory","limits.memory"},
 "namespace_pod_quota_exceeded":{"pods","count/pods"},
 "namespace_service_quota_exceeded":{"services","count/services"},
 "namespace_storage_quota_exceeded":{"requests.storage"},
}
MULT={"":Decimal(1),"n":Decimal("1e-9"),"u":Decimal("1e-6"),"m":Decimal("1e-3"),
      "k":Decimal(1000),"M":Decimal(10)**6,"G":Decimal(10)**9,
      "T":Decimal(10)**12,"P":Decimal(10)**15,"E":Decimal(10)**18,
      **{p+"i":Decimal(1024)**j for j,p in enumerate("KMGTPE",1)}}

def quantity(value):
    m=re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)([a-zA-Z]*)",str(value).strip())
    if not m or m[2] not in MULT: return None
    try:
        n=Decimal(m[1])*MULT[m[2]]
        return n if n.is_finite() and n>=0 else None
    except DecimalException:
        return None

def quota_events(text):
    """Extract triples from one event line, never combine different attempts."""
    result=[]
    for line in text.splitlines():
        if line.lower().count("exceeded quota:") != 1:
            continue
        m=re.search(r"exceeded quota:\s*([\w.-]+),\s*requested:\s*(.*?)\s*,\s*used:\s*(.*?)\s*,\s*limited:\s*(.*)",line,re.I)
        if not m: continue
        pairs = [re.findall(r"([\w./-]+)\s*=\s*([\w.+-]+)", part) for part in m.groups()[1:]]
        if any(len({key for key, _ in group}) != len(group) for group in pairs):
            continue
        maps = [dict(group) for group in pairs]
        for k in sorted(set(maps[0]) & set(maps[1]) & set(maps[2])):
            q=[quantity(d[k]) for d in maps]
            if None not in q:
                result.append({"quota":m[1],"dimension":k,"requested":str(q[0]),"used":str(q[1]),"hard":str(q[2]),"exceeds":compare_number(q[0]+q[1],"gt",q[2]),"quote":line})
    return result

def resource_rows(text):
    """Strict tabular parser for standard kubectl get output.

    Keep exact line and column values; never infer ownership from Pod prefix.
    Ignore layouts that cannot be parsed without ambiguity.
    """
    lines=[l for l in text.splitlines() if l.strip()]
    if len(lines)<2: return []
    headers=re.split(r"\s{2,}",lines[0].strip())
    if not headers or headers[0]!="NAME" or len(headers)<2: return []
    rows=[]
    for line in lines[1:]:
        cols=re.split(r"\s{2,}",line.strip(),maxsplit=len(headers)-1)
        if len(cols)!=len(headers): continue
        rows.append({"values":dict(zip(headers,cols)),"quote":line})
    return rows

def deployment_desired(text):
    values=[]
    for line in text.splitlines():
        m=re.match(r"^\s*Replicas:\s*(\d+)\s+desired\b",line)
        if m: values.append((int(m[1]),line))
    return values

def parsed_fields(record):
    if record.status!="recorded": return {}
    if record.tool=="GetResources":
        rows=resource_rows(record.text)
        return {"resource_rows":rows} if rows else {}
    if record.tool=="DescribeResource":
        fields={}
        for name in ("Name","Namespace","Controlled By","Node","Service Account","Selector","Type","Endpoints"):
            matches=re.findall(r"(?m)^"+re.escape(name)+r":\s*([^\n]+)",record.text)
            if len(matches)==1: fields[name]=matches[0].strip()
        return {"describe_fields":fields,"replicas_desired":deployment_desired(record.text),"quota_events":quota_events(record.text)}
    return {}

def check_local(h, assertion, records, *, bound_workload=None):
    """Return True/False/None (not applicable). Gate only exact calculable claims.

    For quota supports, require actual arithmetic in the same cited rejection.
    For refutation, complete applicable quota history is a semantic requirement;
    a single event cannot establish it. For deployment scale, require exact
    bound workload and positive desired count evidence, not a guessed app name.
    """
    name=assertion["name"]
    if name==h.mechanism+".support" and h.mechanism in QUOTA_DIMENSIONS:
        dims=QUOTA_DIMENSIONS[h.mechanism]
        events=[]
        for c in assertion["citations"]:
            r=records[c["observation_id"]]
            if r.tool=="DescribeResource" and r.arguments.get("namespace")==h.bindings.get("namespace"):
                events += [e for e in quota_events(c["quote"]) if e["dimension"] in dims or (h.mechanism=="namespace_storage_quota_exceeded" and e["dimension"].endswith("/requests.storage"))]
        return bool(events) and all(e["exceeds"] for e in events)
    if h.mechanism=="deployment_zero_replicas" and name in (h.mechanism+".support",h.mechanism+".refute"):
        workload = h.bindings.get("workload") or bound_workload
        if not workload: return False
        values=[]
        for c in assertion["citations"]:
            r=records[c["observation_id"]]
            if r.arguments.get("namespace")!=h.bindings.get("namespace"): continue
            kind=r.arguments.get("resource_type")
            if kind not in ("deployments","deployment","deploy"): continue
            if r.tool=="DescribeResource" and r.arguments.get("name")==workload:
                values.extend(n for n,line in deployment_desired(c["quote"]))
            elif r.tool=="GetResources":
                for row in resource_rows(r.text):
                    v=row["values"]
                    m=re.fullmatch(r"\d+/(\d+)",v.get("READY",""))
                    if v["NAME"]==workload and m and row["quote"] in c["quote"]:
                        values.append(int(m[1]))
        return bool(values) and all((v==0)==name.endswith(".support") for v in values)
    return None
