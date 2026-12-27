"""Offline-only evidence comparisons. No labels, draft, history suffix or score input."""
import re
from pygments import lex
from pygments.lexers.go import GoLexer
from pygments.token import Comment, String

from asrs_scheduling import ANTI, CORDON, SELECTOR, TAINT, check, event_counts
from cdea_actions import select_check
from cdea_backend_routes import endpoint_list
from cdea_node_probe import node_history
from evidence88 import annotate, plan as prior
from observation_helpers import field, named, rows, resource_type, inventory
from performance_code_scope import ledger_source_scope


def observed(ledger, tool):
    for e in ledger.entries:
        a=e["args"]
        if (e["tool"]==tool and e["status"]=="observed" and not e.get("error")
                and a.get("namespace",ledger.namespace)==ledger.namespace):
            yield e["step"],a,ledger.raw(e["step"])


def unique(items):
    values=list(items)
    return values[0] if len(values)==1 else None


def scoped_read(l, kinds, name):
    matches=[e for e in l.entries if e["tool"]=="DescribeResource" and
             resource_type(e["args"]) in kinds and e["args"].get("name")==name
             and e["args"].get("namespace")==l.namespace]
    if not matches:
        return None
    raw=l.raw(matches[0]["step"])
    if (any(e["status"]!="observed" or e.get("error") or l.raw(e["step"])!=raw for e in matches)
            or not named(raw,l.namespace,name)):
        return False
    return matches[0]["step"],raw


def ask(l,reg,goal,tool,args,ref,question):
    w=check(tool,args,ref,question,"No corroboration or conflicting scope. Leave this question open.")
    wire,_=select_check([w],l,reg)
    return (goal,wire) if wire else None


def description(l,reg,goal,kind,name,ref,question):
    return ask(l,reg,goal,"DescribeResource",dict(namespace=l.namespace,resource_type=kind,name=name),ref,question)


def wide(l,selector=None):
    for j,a,raw in observed(l,"GetResources"):
        if (resource_type(a)!="pods" or a.get("namespace")!=l.namespace or a.get("name")
                or a.get("field_selector") or a.get("limit") or a.get("label_selector")!=selector):
            continue
        table=rows(raw,["NAME","READY","STATUS","RESTARTS","AGE","IP","NODE"])
        pods=inventory(raw)
        if table and len(table)==len(pods)==len(raw.strip().splitlines())-1 and all(len(v)>=7 for v in table.values()):
            yield j,[(n,r[5],r[6]) for n,r in table.items() if r[2]=="Running"
                     and pods[n]["expected"]==pods[n]["ready"]>0]


def selected(l,reg,selector,ref,goal):
    return ask(l,reg,goal,"GetResources",dict(namespace=l.namespace,resource_type="pods",
               label_selector=selector,output_wide=True),ref,"Locate ready backends in the observed selector scope.")


def ports(l):
    out={}
    for j,a,raw in observed(l,"GetResources"):
        if resource_type(a) not in {"service","services","svc"} or a.get("namespace")!=l.namespace:
            continue
        table=rows(raw,["NAME","TYPE","CLUSTER-IP","EXTERNAL-IP","PORT(S)"])
        if len(table)!=len(raw.strip().splitlines())-1:
            continue
        for name,r in table.items():
            if len(r)<5 or r[1]!="ClusterIP" or r[2]=="None":
                continue
            parts=r[4].split(",")
            if not all(re.fullmatch(r"[1-9]\d{0,4}/TCP",x) for x in parts):
                out[name]=None
                continue
            values=frozenset(int(x.split("/")[0]) for x in parts)
            if max(values)>65535 or (name in out and (not out[name] or out[name][1]!=values)):
                out[name]=None
            elif name not in out:
                out[name]=(j,values)
    return out


def address_deltas(pod,services):
    # Literal host:port in a single container environment. No external names, URLs or defaults.
    if (pod.count("    Environment:")!=1 or not re.search(r"(?m)^Containers:\s*$",pod)
            or re.search(r"(?m)^(Init Containers|Ephemeral Containers):",pod)
            or len(re.findall(r"(?m)^  [^ \n:]+:[ \t]*$",pod.partition("Containers:")[2].split("Conditions:")[0]))!=1):
        return []
    env=pod.partition("    Environment:")[2]
    block=re.split(r"\n(?=\S| {1,5}\S)",env,1)[0]
    found=re.findall(r"(?m)^      ([A-Za-z_]\w*):[ \t]+([a-z0-9-]+):([1-9]\d{0,4})[ \t]*$",block)
    if len({k for k,_,_ in found})!=len(found):
        return []
    return [(host,int(port),services[host][0]) for _,host,port in found
            if services.get(host) and int(port)<=65535 and int(port) not in services[host][1]]


def route(l,reg):
    """Follow one logged host through one endpoint IP, ready Pod and explicit controller owner."""
    services=ports(l)
    logs=[(j,h) for j,_,raw in observed(l,"GetErrorLogs")
          for h in re.findall(r"\blookup ([a-z0-9-]+) [^\n]{0,120}no such host",raw)]
    host=unique(set(h for _,h in logs))
    if not host or not services.get(host):
        return None,None
    svc=scoped_read(l,{"service","services","svc"},host)
    if svc is None:
        return description(l,reg,"route_service","service",host,services[host][0],
                           "Bind the queried host to its captured endpoint and selector."),None
    if not svc:
        return None,None
    sr,raw=svc
    selector=field(raw,"Selector")
    ep=unique(endpoint_list(field(raw,"Endpoints")))
    if not ep or len(re.findall(r"(?m)^Endpoints:",raw))!=1 or not re.fullmatch(r"[\w.-]+=[\w.-]+",selector):
        return None,None
    tables=list(wide(l,selector))+list(wide(l))
    if not tables:
        return selected(l,reg,selector,sr,"route_inventory"),None
    matches=[(j,n) for j,table in tables for n,ip,node in table if ip==ep[0]]
    if any(sum(ip==ep[0] for _,ip,_ in table)!=1 for _,table in tables) or len({n for j,n in matches})!=1:
        return None,None
    ref,name=matches[0]
    result=scoped_read(l,{"pods"},name)
    if result is None:
        return description(l,reg,"route_pod","pod",name,ref,
                           "Verify endpoint IP, selector, readiness and dependency addresses on the backend."),None
    if not result:
        return None,None
    pr,pod=result
    obj=dict(l.facts("pod")).get(pr,{})
    key,value=selector.split("=")
    owner=obj.get("owner","").split("/")
    if (obj.get("status")!="Running" or (obj.get("labels") or {}).get(key)!=value
            or field(pod,"IP")!=ep[0] or len(owner)!=2 or owner[0]!="ReplicaSet" or
            not re.search(r"(?m)^\s*Ready\s+True\s*$",pod)):
        return None,None
    diff=unique(address_deltas(pod,services))
    if not diff:
        return None,None
    rs=scoped_read(l,{"replicasets"},owner[1])
    if rs is None:
        return description(l,reg,"route_owner","replicaset",owner[1],pr,
                           "Verify the workload controlling the backend with the discrepant address."),None
    if not rs:
        return None,None
    rr,raw=rs
    app=field(raw,"Controlled By").split("/")
    if len(app)!=2 or app[0]!="Deployment" or not app[1]:
        return None,None
    return None,dict(fault_object="app/"+app[1],root_cause="service_env_var_address_mismatch",
                     kind="address_delta",refs=sorted({logs[0][0],sr,ref,pr,rr,diff[2],services[host][0]}),
                     limit="Client overrides and incident path unknown.")


def peer_selector(affinity,ns):
    if not isinstance(affinity,dict):
        return None
    anti=affinity.get("podAntiAffinity")
    terms=anti.get("requiredDuringSchedulingIgnoredDuringExecution") if isinstance(anti,dict) else None
    if not isinstance(terms,list) or len(terms)!=1 or not isinstance(terms[0],dict):
        return None
    t=terms[0]
    if (set(t)-{"topologyKey","labelSelector","namespaces"} or t.get("namespaces",[ns])!=[ns]
            or not isinstance(t.get("topologyKey"),str) or not t.get("topologyKey")):
        return None
    s=t.get("labelSelector")
    if not isinstance(s,dict):
        return None
    if set(s)=={"matchLabels"} and isinstance(s["matchLabels"],dict) and len(s["matchLabels"])==1:
        k,v=next(iter(s["matchLabels"].items()))
    elif set(s)=={"matchExpressions"} and isinstance(s["matchExpressions"],list) and len(s["matchExpressions"])==1:
        x=s["matchExpressions"][0]
        if not isinstance(x,dict) or set(x)!={"key","operator","values"} or x["operator"]!="In" or not isinstance(x["values"],list) or len(x["values"])!=1:
            return None
        k,v=x["key"],x["values"][0]
    else:
        return None
    if isinstance(k,str) and isinstance(v,str) and re.fullmatch(r"[\w./-]+=[\w.-]+",k+"="+v):
        return k+"="+v,t["topologyKey"]


def anti_path(l,reg,reverse=False,one=False):
    """Admit dependencies only for an explicit anti-affinity event, never mixed restrictions alone."""
    active=[]
    for j,pod in l.facts("pod"):
        events=pod["scheduler_events"]
        if pod["status"]!="Pending" or len(events)!=1:
            continue
        counts,_,unknown=event_counts(events[0]["restrictions"])
        if not unknown and ANTI in counts:
            active.append((j,pod))
    if len(active)!=1 or len(l.facts("cluster"))!=1 or not l.facts("cluster")[0][1]:
        return None
    j,pod=active[0]
    app=(pod.get("labels") or {}).get("app")
    item=unique((c,i) for c,i in l.evaluated if app and c.identity==ANTI+"@app/"+app
                and i.get("candidate_source")=="observed" and i.get("pod")==pod["name"])
    if not item or pod["scheduler_events"][0]["nodes"]!=l.facts("cluster")[0][1]["count"]:
        return None
    c,i=item
    if one and i.get("anti_affinity_witness_refs") and c.conditions["M"]=="supported":
        return "partial_placement",None
    if c.conditions["M"]!="unknown" and not i.get("anti_affinity_witness_refs"):
        return None
    if c.conditions["B"]=="unknown":
        wire=unique(w for w in i.get("next_checks",[]) if w["basis"]==j and
                    resource_type(w["arguments"])=="replicasets" and
                    pod["owner"]=="ReplicaSet/"+w["arguments"]["name"])
        approved=select_check([wire],l,reg)[0] if wire else None
        return ("anti_owner",approved) if approved else None
    if c.conditions["B"]!="supported":
        return None
    rs=unique(r for r,o in l.facts("replicasets") if o["name"]==i["replicaset"] and o["owner"]=="Deployment/"+app)
    if rs is None:
        return None
    dep=scoped_read(l,{"deployments"},app)
    if dep is None:
        return description(l,reg,"anti_deployment","deployment",app,rs,"Verify the active ReplicaSet before interpreting affinity.")
    if not dep or field(dep[1],"NewReplicaSet").split()[:1]!=[i["replicaset"]]:
        return None
    templates=[(r,m) for r,m in l.facts("manifest") if m["name"]==app]
    if not templates:
        return ask(l,reg,"anti_template","GetAppYAML",{"app_name":app},dep[0],
                   "Distinguish required from preferred placement constraints.")
    if len(templates)!=1 or sum(1 for e in l.entries if e["tool"]=="GetAppYAML" and e["args"].get("app_name")==app)!=1:
        return None
    r,m=templates[0]
    pred=peer_selector(m["affinity"],l.namespace)
    if not pred:
        return None
    selector,topology=pred
    tables=list(wide(l,selector))
    if not tables:
        return selected(l,reg,selector,r,"anti_inventory")
    if len(tables)!=1:
        return None
    basis,peers=tables[0]
    nodes={n["name"]:n["labels"].get(topology) for n in l.facts("cluster")[0][1]["nodes"]}
    remaining=set(i.get("non_cordoned_nodes",[]))-set(i.get("anti_affinity_witness_refs",{}))
    if not remaining or not all(isinstance(v,str) and v for v in nodes.values()) or not all(nodes.get(n) for n in remaining):
        return None
    # Only pursue a complete set of uniquely witnessed remaining domains.
    domains={nodes[n] for n in remaining}
    group=[(n,nodes.get(node)) for n,ip,node in peers if nodes.get(node) in domains and n!=pod["name"]]
    if len(group)!=len(domains) or {k for n,k in group}!=domains:
        return None
    # No batch describe. Use receipt order (or reversed order in the control), then re-plan.
    name=group[-1 if reverse else 0][0]
    return description(l,reg,"anti_peer","pod",name,basis,"Test the effective peer labels and placement in this topology.")


def code_signals(raw):
    """Narrow syntactic leads from displayed Go. Exclude comments and string literals."""
    code="".join(" " if t in Comment or t in String else v for t,v in lex(raw,GoLexer()))
    compact=re.sub(r"\s+","",code)
    found=[]
    if re.search(r"(\w+):=time\.Now\(\)for\{iftime\.Now\(\)\.Sub\(\1\)>[1-9]\d*\*time\.\w+\{break\}\}",compact):
        found.append("code_busy_loop")
    for loop in re.finditer(r"for(\w+):=0;\1<([1-9]\d{0,7});\1\+\+\{([^{}]*)\}",compact):
        if int(loop[2])>=2 and re.search(r"os\.Open\([^)]*\).*?\.ReadAll\(\)",loop[3]):
            found.append("code_excessive_file_reads")
            break
    if found and "time.Sleep(" in compact:
        found.append("code_artificial_delay")
    return found


def comparisons(l):
    """Only same-object, source-bound assertions. No inference of last constraint or recovery."""
    out=[]
    for c,i in l.evaluated:
        cause,_,app=c.identity.partition("@")
        if (cause!=CORDON or i.get("candidate_source")!="observed"
                or not all(c.conditions.get(k)=="supported" for k in "BM")
                or i.get("unclassified_restrictions")):
            continue
        w=i.get("displayed_removal_witnesses") or {}
        evidence=i.get("captured_placement_predicates") or {}
        blocked=evidence.get("blocked",{})
        if not w.get(CORDON) or not w.get(SELECTOR) or set(w)!={CORDON,SELECTOR,TAINT}:
            continue
        if not i.get("competition_scope_key") or not any(k.identity==SELECTOR+"@"+app and info.get("competition_scope_key")==i.get("competition_scope_key")
                   and info.get("candidate_source")=="observed" and all(k.conditions.get(key)=="supported" for key in "BM")
                   for k,info in l.evaluated):
            continue
        reads=[(j,node_history(raw,a["name"])["status"]) for j,a,raw in observed(l,"DescribeResource")
               if resource_type(a) in ("node","nodes") and a.get("name") in w[CORDON]]
        transition=unique(reads)
        out.append(dict(fault_object=app,kind="placement",refs=sorted(set(evidence["refs"]+[j for j,_ in reads])),
                        exclusive={k:len(w[k]) for k in sorted(w)},ordinary_taint_seen=bool(blocked[TAINT]),
                        direction=transition[1] if transition else "unknown",incident_order="unknown",
                        limit="Both restrictions contribute. Neither alone covers all displayed nodes. No inferred winner."))
    return out


def packet(l,reg):
    if l.state.get("conflicts") or l.state.get("conflicting_pods") or any(
            "conflict" in c.conditions.values() for c,_ in l.evaluated):
        return []
    results=comparisons(l)
    _,delta=route(l,reg)
    if delta:
        results.append(delta)
    for j,a,raw in observed(l,"GetSourceCode"):
        app=a.get("app_name")
        if not app or not isinstance(a.get("file_path"),str) or not a["file_path"].endswith(".go"):
            continue
        scope=ledger_source_scope(l,app)
        if scope["conflict_count"] or j not in scope["source_refs"]:
            continue
        for cause in code_signals(raw):
            results.append(dict(kind="source",refs=sorted({j,*scope["listing_refs"]}),fault_object="app/"+app,
                                root_cause=cause,limit="Displayed structure only. Execution and effect unknown."))
    pods=dict(l.facts("pod"))
    for n in annotate(l):
        j=n["ref"]
        if j not in pods:
            continue
        raw=l.raw(j)
        if n["code"]=="probe_restart" and re.search(r"(?m)^\s*Warning\s+Unhealthy\s+.*Liveness probe failed: timeout:",raw):
            if re.search(r"(?m)^\s*Liveness:\s+.*delay=\d+s timeout=\d+s period=\d+s .*#failure=\d+",raw):
                results.append(dict(kind="probe_timeout",refs=[j],exit137=bool(re.search(r"Exit Code:\s+137\b",raw)),
                                    explicit_oom=bool(re.search(r"Reason:\s+OOMKilled\b",raw)),
                                    limit="Probe triggered restart. Do not infer timing defect or OOM from exit code alone."))
        if n["code"]=="image_lookup":
            results.append(dict(kind="pull_resolver",refs=[j],
                                limit="Resolver failed during pull. Verify registry identity separately."))
    return results


MODES=("current","direct","route","anti","combined","defer_history","defer_broad","screen","one","reverse","selective")


def plan(l,reg,mode):
    if mode not in MODES:
        raise ValueError(mode)
    goal,wire=prior(l,reg,"current" if mode=="current" else "direct")
    if mode in ("current","direct") or goal in ("conflict","reuse","unresolved_tie"):
        return goal,wire
    if (mode in ("defer_history","selective") and wire and goal=="independent_state"
            and resource_type(wire["arguments"])=="nodes" and comparisons(l)):
        return "history_deferred",None
    if mode!="route" and goal in ("handoff","local_evidence"):
        extra=anti_path(l,reg,reverse=mode=="reverse",one=mode in ("one","reverse","selective"))
        if extra:
            if mode=="screen" and extra[0]=="anti_peer":
                return "peers_deferred",None
            return extra
    if mode!="anti" and goal in ("coverage","handoff") and any(n["code"]=="lookup" for n in annotate(l)):
        extra,delta=route(l,reg)
        if extra:
            return extra
        if delta:
            return "address_delta",None
        # A scoped route question is still open; a controller census does not test it.
        return "route_unresolved",None
    if mode=="defer_broad" and goal=="coverage":
        return "coverage_deferred",None
    return goal,wire


def verification(l,alternatives):
    """Keep observed mixed placement claims visible as open issues without promoting a lone verified cause."""
    scopes=[]
    open_objects=set()
    for j,pod in l.facts("pod"):
        events=pod["scheduler_events"]
        app=(pod.get("labels") or {}).get("app")
        if not app or pod["status"]!="Pending" or len(events)!=1:
            continue
        counts,_,unknown=event_counts(events[0]["restrictions"])
        if len(counts)<2 and not unknown:
            continue
        obj="app/"+app
        verified={h["root_cause"] for h in alternatives if h["fault_object"]==obj}
        if not verified:
            continue
        missing=set(counts)-verified
        scope=dict(ref=j,reported=len(counts),open=len(missing),unknown=bool(unknown))
        if missing or unknown:
            open_objects.add(obj)
        if ANTI in counts:
            record=unique(i for c,i in l.evaluated if c.identity==ANTI+"@"+obj
                          and i.get("pod")==pod["name"] and i.get("candidate_source")=="observed")
            if record:
                witnesses=record.get("anti_affinity_witness_refs",{})
                rem=set(record.get("non_cordoned_nodes",[]))
                scope.update(remaining=len(rem),peer_nodes=len(rem & set(witnesses)),
                             peer_refs=sorted({r for v in witnesses.values() for r in v}),
                             coverage_complete=bool(rem and rem<=set(witnesses)))
        scopes.append(scope)
    return dict(issues=scopes,alternatives=[h for h in alternatives if h["fault_object"] not in open_objects])

