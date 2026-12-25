"""Bounded public Kubernetes observation grammar; unsupported views remain unknown.

No archive, benchmark, label, API or environment access. Names are extracted only
from registered, scoped receipts. No name prefix/suffix inference or global ranking.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import re
from .planner import Goal, Query, Read, Snapshot

DNS = re.compile(r"[a-z0-9](?:[-a-z0-9]{0,61}[a-z0-9])?")
def name(s):
    return isinstance(s,str) and len(s)<=253 and all(DNS.fullmatch(i) for i in s.split("."))

ALIASES = {a:k for k,group in {
    "deployments":("deployment","deployments","deploy"),
    "replicasets":("replicaset","replicasets","rs"),
    "resourcequota":("resourcequota","resourcequotas"),
}.items() for a in group}

def question(registry, namespace, tool, args):
    """Restrict to one captured diagnostic/view; use the real registered schema."""
    if tool!="DescribeResource" or not isinstance(args,dict) or set(args)!={"resource_type","name","namespace"}:
        return None
    if args["namespace"]!=namespace or not name(namespace) or not name(args["name"]):
        return None
    tag=args["resource_type"]
    kind=ALIASES.get(tag.lower()) if isinstance(tag,str) else None
    registered=registry.get(tool)
    if not kind or not registered or registered.args_schema is None:
        return None
    try:
        sch=registered.args_schema
        if set(sch.model_fields)!={"resource_type","name","namespace"}:
            return None
        wire=sch.model_validate(args,strict=True).model_dump(exclude_none=True)
        if wire!=args:
            return None
    except (ValueError,TypeError,AttributeError):
        return None
    return Query(kind,namespace,args["name"])

def sections(raw):
    fields={}; key=None
    for line in raw.splitlines():
        if m:=re.fullmatch(r"([A-Za-z][A-Za-z0-9 -]*):[ \t]*(.*)",line):
            key=m[1]
            if key in fields: raise ValueError("duplicate named section")
            fields[key]=[m[2].strip()]
        elif key and line[:1].isspace():
            fields[key].append(line.strip())
        elif line.strip():
            key=None
    return fields

def one(f,k):
    return f[k][0] if k in f and len(f[k])==1 else ""

def values(lines,key):
    ans=[x.split(":",1)[1].strip() for x in lines if x.startswith(key+":")]
    return ans[0] if len(ans)==1 else ""

@dataclass(frozen=True)
class Event:
    family: str
    obj: str
    dimension: str
    relation: str  # exceeded / incomplete / inconsistent / not_found

@dataclass(frozen=True)
class Detail:
    query: Query
    uid: str
    peer: str
    owner_uid: str
    birth: str
    counts: tuple[int,int]
    shortage: bool
    failure: bool
    account: str
    events: tuple[Event,...]
    limits: tuple[tuple[str,str,str],...]

QNAME=r"[a-z0-9](?:[a-z0-9./-]*[a-z0-9])?"
ATOM=re.compile(r"([0-9]{1,15}(?:\.[0-9]{1,6})?)(m|Ki|Mi|Gi|Ti)?")
def quantity(dim,v):
    m=ATOM.fullmatch(v)
    if not m:return None
    unit=m[2] or ""
    if dim in ("cpu","requests.cpu","limits.cpu") and unit in ("","m"):
        return Decimal(m[1])*(Decimal("0.001") if unit else 1)
    if dim in ("memory","requests.memory","limits.memory") and unit in ("","Ki","Mi","Gi","Ti"):
        return Decimal(m[1])*(1024**("","Ki","Mi","Gi","Ti").index(unit))
    if (dim=="pods" or dim.startswith("count/")) and unit=="" and "." not in m[1]:
        return Decimal(m[1])
    return None

def quantities(text):
    d={}
    for part in text.split(","):
        m=re.fullmatch(r"\s*("+QNAME+r")=([^\s,]+)\s*",part)
        if not m or m[1] in d:return None
        d[m[1]]=m[2]
    return d or None

def event_row(line,ns):
    # Only the exact registered native RS Events row (not annotation/other sources).
    m=re.fullmatch(r"Warning\s+FailedCreate\s+\S+(?:\s+\(x[0-9]+ over [^)]+\))?\s+replicaset-controller\s+(.+)",line)
    if not m:return None
    msg=m[1]
    q=re.fullmatch(r'Error creating: pods "[^"\n]*" is forbidden: exceeded quota: ([^,\s]+)(.*)',msg)
    if q and name(q[1]):
        if q[2]=="":return [Event("quota",q[1],"","incomplete")]
        a=re.fullmatch(r", requested: (.+?), used: (.+?), limited: (.+)",q[2])
        if not a:return [Event("quota",q[1],"","incomplete")]
        r,u,h=(quantities(a[i]) for i in (1,2,3))
        if not r or not u or not h or set(r)!=set(u) or set(r)!=set(h):
            return [Event("quota",q[1],"","incomplete")]
        out=[]
        for k in sorted(r):
            req,used,hard=(quantity(k,x[k]) for x in (r,u,h))
            state="incomplete" if None in (req,used,hard) else ("exceeded" if req>0 and used+req>hard else "inconsistent")
            out.append(Event("quota",q[1],k,state))
        return out
    a=re.fullmatch(r'Error creating: pods "[^"\n]*" is forbidden: error looking up service account ([^/\s]+)/([^:\s]+): serviceaccount "([^"]+)" not found',msg)
    if a and a[1]==ns and a[2]==a[3] and name(a[2]):return [Event("account",a[2],"","not_found")]
    return []  # scoped FailedCreate, outside the factual rule set

def parse(q,raw):
    if not isinstance(raw,str):return None
    try:f=sections(raw)
    except ValueError:return None
    if one(f,"Name")!=q.name or one(f,"Namespace")!=q.namespace:return None
    uid=one(f,"UID"); getu=one(f,"Owner UID")
    if any(k in f and not one(f,k) for k in ("UID","Owner UID")):return None
    account=values(f.get("Pod Template",[]),"Service Account")
    if not name(account):account=""
    birth=one(f,"CreationTimestamp") or one(f,"Creation Timestamp")
    if "CreationTimestamp" in f and "Creation Timestamp" in f:return None
    empty=dict(query=q,uid=uid,peer="",owner_uid=getu,birth=birth,counts=(0,0),shortage=False,failure=False,account=account,events=(),limits=())
    if q.kind=="deployments":
        a=re.fullmatch(r"([0-9]{1,9}) desired \| ([0-9]{1,9}) updated \| ([0-9]{1,9}) total \| ([0-9]{1,9}) available \| ([0-9]{1,9}) unavailable",one(f,"Replicas"))
        peer=re.fullmatch(r"(\S+) \(([0-9]{1,9})/([0-9]{1,9}) replicas created\)",one(f,"NewReplicaSet"))
        if not a or not peer or not name(peer[1]):return None
        if int(a[4])>int(a[3]) or int(a[2])>int(a[3]):return None
        rs=[z.split() for z in f.get("Conditions",[])[1:]]
        conditions=[z[1:3] for z in rs if len(z)>=3 and z[0]=="ReplicaFailure"]
        if len(conditions)>1:return None
        return Detail(**(empty|dict(peer=peer[1],counts=(int(peer[2]),int(peer[3])), shortage=int(a[1])>int(a[4]) and int(a[5])>0,
                                     failure=conditions==[["True","FailedCreate"]])))
    if q.kind=="replicasets":
        peer=re.fullmatch(r"Deployment/(\S+)",one(f,"Controlled By"));a=re.fullmatch(r"([0-9]{1,9}) current / ([0-9]{1,9}) desired",one(f,"Replicas"))
        if not peer or not name(peer[1]) or not a:return None
        recognized=[r for z in f.get("Events",[])[1:] if (r:=event_row(z,q.namespace)) is not None]
        return Detail(**(empty|dict(peer=peer[1],counts=(int(a[1]),int(a[2])),shortage=int(a[1])<int(a[2]),failure=bool(recognized),
                                     events=tuple(sorted({e for row in recognized for e in row},key=repr)))))
    # Normal kubectl describe resourcequota may print the Resource / Used / Hard table
    # without a section heading. A complete, unambiguous single table is required.
    lines=[z.strip().split() for z in raw.splitlines() if z.strip()]
    starts=[i for i,z in enumerate(lines) if z==["Resource","Used","Hard"]]
    if len(starts)!=1:return None
    limits=[];seen=set()
    for z in lines[starts[0]+1:]:
        if all(x and set(x)=={"-"} for x in z):continue
        if len(z)!=3 or z[0] in seen or not re.fullmatch(QNAME,z[0]):return None
        if quantity(z[0],z[1]) is None or quantity(z[0],z[2]) is None:return None
        seen.add(z[0]);limits.append(tuple(z))
    if not limits:return None
    return Detail(**(empty|dict(limits=tuple(sorted(limits)))))


@dataclass(frozen=True)
class Receipt:
    ref:int
    origin:str
    tool:str
    args_json:str
    query:Query|None
    raw:str|None
    error:str|None
    detail:Detail|None
    status:str


def examine(receipts, namespace, valid_query):
    """Rebuild the state from actual scoped receipts; one read never proves exclusivity.

    B means the present captured reciprocal Deployment↔RS relationship; M
    means a matching reported local rejection. L (incident linkage) and X
    (exclusion) are intentionally unknown in this initial knowledge bundle.
    """
    s=Snapshot();by={}
    for e in receipts:
        if e.query:
            by.setdefault(e.query,[]).append(e)
            s.sources[e.ref]=(e.query.kind,e.query.namespace,e.query.name)
    view={};amb={};conflicting_queries=set()
    for q,rs in by.items():
        distinct={e.detail for e in rs}
        refs=frozenset(e.ref for e in rs)
        if len(distinct)==1 and None not in distinct:view[q]=(rs[0].detail,refs)
        else:
            amb[q]=refs
            if len(distinct-{None})>1:conflicting_queries.add(q)
    deps={q.name:(z,r) for q,(z,r) in view.items() if q.kind=="deployments"}
    reps={q.name:(z,r) for q,(z,r) in view.items() if q.kind=="replicasets"}
    # Preserve names implicated in qualified ambiguity (never turn disagreement into a read).
    unsafe=set();conflict_refs={};uncertain_refs={}
    def inhibit(names,refs,conflict):
        out=conflict_refs if conflict else uncertain_refs
        for n in names:
            unsafe.add(n);out.setdefault(n,set()).update(refs)
    for q,refs in amb.items():
        names=({q.name} if q.kind=="deployments" else
               {e.detail.peer for e in by[q] if e.detail}|{n for n,(d,_) in deps.items() if d.peer==q.name} if q.kind=="replicasets" else set())
        inhibit(names,refs,q in conflicting_queries)
        s.notes.add("conflicting_view" if q in conflicting_queries else "unavailable_or_unparsed_view")
    pointers={}
    for n,(d,_) in deps.items():pointers.setdefault(d.peer,set()).add(n)
    for n,(d,_) in deps.items():
        r=reps.get(d.peer)
        if len(pointers[d.peer])>1:
            inhibit(pointers[d.peer],set().union(*(deps[x][1] for x in pointers[d.peer])),True)
        if r and (r[0].peer!=n or d.uid and r[0].owner_uid and d.uid!=r[0].owner_uid):
            inhibit((n,r[0].peer),deps[n][1]|r[1],True)
        if r and d.counts!=r[0].counts:
            inhibit((n,),deps[n][1]|r[1],False);s.notes.add("replica_counts_disagree_time_unknown")
    for rn,(r,_) in reps.items():
        if r.peer in deps and deps[r.peer][0].peer!=rn:
            # A Deployment may legitimately own multiple prior ReplicaSets.
            s.notes.add("inactive_replicaset_not_a_current_witness")
    names={n for n,(d,_) in deps.items() if d.shortage and d.failure}
    names|={r.peer for r,_ in reps.values() if r.shortage and r.failure and
            (r.peer not in deps or deps[r.peer][0].peer==r.query.name and deps[r.peer][0].failure and deps[r.peer][0].shortage)}
    # Unqualified input alone cannot manufacture a new hypothesis.
    names|=set(conflict_refs)
    registered={}
    def offer(q,need,provide,refs):
        if valid_query(q):
            out,basis=registered.setdefault((q,frozenset(need)),(set(),set()))
            out.update(provide);basis.update(refs)
    def mark(v="unknown",refs=()):return (v,tuple(sorted(refs)))
    for n in sorted(names):
        group=(namespace,n);binding=group+("reciprocal_active_binding",);dp=deps.get(n)
        rp=reps.get(dp[0].peer) if dp else None
        owned=[x for x in reps.values() if x[0].peer==n and x[0].failure and x[0].shortage]
        if not dp and len(owned)==1:rp=owned[0]
        mismatch=n in unsafe or not dp and len(owned)>1
        rr=rp[0] if rp else None;dd=dp[0] if dp else None
        refs=(dp[1] if dp else frozenset())|(rp[1] if rp else frozenset())
        bad=n in conflict_refs or not dp and len(owned)>1
        if bad:
            refs=refs|frozenset(conflict_refs.get(n,()))|frozenset().union(*(x[1] for x in owned))
            s.conflicts[binding]=refs;s.notes.add("ambiguous_scope_or_identity")
        bound=bool(not mismatch and dp and rp and dd.peer==rr.query.name and rr.peer==n and
                   dd.shortage and dd.failure and rr.shortage)
        if bound:s.facts[binding]=refs
        account=dd.account if dd else (rr.account if rr else "")
        kinds={("other","","")}
        ev=rr.events if rr and not mismatch else ()
        quotas=[e for e in ev if e.family=="quota"]
        kinds.update((e.family,e.obj,e.dimension) for e in ev)
        if not quotas:kinds.add(("quota","",""))
        if account:kinds.add(("account",account,""))
        mechkeys=[]
        s.notes.add("M_is_a_displayed_local_rejection_not_incident_attribution")
        s.notes.add("event_time_incident_link_and_competition_coverage_unverified")
        for fam,obj,dim in sorted(kinds):
            h=group+(fam,obj,dim);m=h+("reported_mechanism",)
            states={axis:mark() for axis in "BMLX"}
            if bound:states["B"]=mark("supported",refs)
            elif bad:states["B"]=mark("conflict",refs)
            s.candidates[h]=states
            if fam=="other":continue
            s.goals.add(Goal(binding,h,"B",group))
            s.goals.add(Goal(m,h,"M",group,fam+":"+obj+":"+dim))
            mechkeys.append(m)
            evidence={e.relation for e in ev if (e.family,e.obj,e.dimension)==(fam,obj,dim)}
            if bound and fam=="account" and (not account or obj!=account or rr.account!=dd.account):
                evidence=set()  # never infer identity from a similar Pod/SA name
            if bound and len(evidence)==1 and evidence<= {"exceeded","not_found"}:
                states["M"]=mark("supported",rp[1]);s.facts[m]=rp[1]
            elif bound and ("inconsistent" in evidence or len(evidence)>1):
                states["M"]=mark("conflict",rp[1]);s.conflicts[m]=rp[1]
            if fam=="quota" and obj and evidence & {"incomplete","inconsistent"} and not mismatch:
                # Independent current config is context, not the historical event's missing arithmetic.
                k=group+("current_quota_configuration",obj,dim);q=Query("resourcequota",namespace,obj)
                if q in view:
                    z,zrefs=view[q]
                    if any(not dim or row[0]==dim for row in z.limits):s.facts[k]=zrefs
                s.goals.add(Goal(k,h,"context",group))
                offer(q,[binding],[k],rp[1])
        if mismatch:continue
        if dp and dd.shortage and dd.failure and not rp:
            offer(Query("replicasets",namespace,dd.peer),[],[binding,*mechkeys],dp[1])
        if rp and rr.shortage and rr.failure and not dp:
            offer(Query("deployments",namespace,n),[],[binding],rp[1])
    for (q,needs),(out,basis) in registered.items():
        s.reads.add(Read(q,needs,frozenset(out),frozenset(basis)))
    return s
