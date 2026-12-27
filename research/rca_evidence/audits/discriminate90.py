"""Scoped scheduling questions for offline CDEA replay. No label, score or draft access."""
import re

from asrs_placement_sets import anti_affinity_witnesses, selector_matches
from asrs_scheduling import ANTI, CORDON, SELECTOR, TAINT, event_counts
from cdea_node_probe import age_bounds, node_history
from contrast89 import (description, observed, peer_selector, plan as previous, scoped_read,
                        unique, wide)
from evidence_ledger import deployment_manifest
from observation_helpers import field, inventory, label_map, resource_type, rows
from placement_observations import displayed_values
from placement_timing83 import failure_age, order
from placement_window84 import created, gap, pod_age

MODES=("current","direct","combined","selective","all_domains","targeted","structural")


def scope(ledger):
    """One observed pair on the very same Pending Pod. Ambiguity never picks a winner."""
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return None
    groups={}
    for c,i in ledger.evaluated:
        cause,_,obj=c.identity.partition("@")
        key=i.get("competition_scope_key")
        if ("conflict" in c.conditions.values() or i.get("unclassified_restrictions")):
            return None
        if (not key or i.get("validator")!="snapshot_scheduling" or i.get("candidate_source")!="observed"
                or not obj.startswith("app/") or not all(c.conditions.get(k)=="supported" for k in "BM")
                or "refuted" in c.conditions.values()):
            continue
        g=groups.setdefault((tuple(key),obj,i.get("pod"),i.get("replicaset")),{})
        if cause in g:
            return None
        g[cause]=i
    if len(groups)!=1:
        return None
    (_,obj,pod,rs),g=next(iter(groups.items()))
    if set(g) not in ({CORDON,SELECTOR},{CORDON,ANTI}):
        return None
    other=next(k for k in g if k!=CORDON)
    info=g[other]
    dom=info.get("placement_domain")
    if not dom or dom!=g[CORDON].get("placement_domain"):
        return None
    p=scoped_read(ledger,{"pods"},pod)
    owner=scoped_read(ledger,{"replicasets"},rs)
    cluster=unique(ledger.facts("cluster"))
    if not p or not owner or not cluster or not cluster[1]:
        return None
    facts=dict(ledger.facts("pod")).get(p[0],{})
    events=facts.get("scheduler_events",[])
    if (len(events)!=1 or facts.get("status")!="Pending" or facts.get("owner")!="ReplicaSet/"+rs
            or field(owner[1],"Controlled By")!="Deployment/"+obj[4:]):
        return None
    counts,_,unknown=event_counts(events[0]["restrictions"])
    nodes={x["name"]:x["labels"] for x in cluster[1]["nodes"]}
    if (unknown or set(counts)!=set(g) or len(nodes)!=events[0]["nodes"] or set(nodes)!=set(dom["nodes"])
            or set(dom["refs"])!={p[0],owner[0],cluster[0]}):
        return None
    return dict(other=other,app=obj[4:],pod=pod,rs=rs,p=p,owner=owner,info=info,nodes=nodes,
                disabled=set(dom["cordoned_nodes"]),refs=dom["refs"])


def capacity_bound(replicas,labels,rule,domains):
    """Upper bound on self-repelling replicas under one fixed required rule."""
    if type(replicas)!=int or replicas<=0 or not domains or not all(isinstance(x,str) and x for x in domains):
        return None
    try:
        if not selector_matches(labels,rule):
            return None
    except (KeyError,TypeError,ValueError):
        return None
    return max(0,replicas-len(set(domains)))


def topology(l,s):
    dep=scoped_read(l,{"deployments"},s["app"])
    template=unique((j,m) for j,m in l.facts("manifest") if m["name"]==s["app"])
    if not dep or not template or field(dep[1],"NewReplicaSet").split()[:1]!=[s["rs"]]:
        return None,None
    j,m=template
    pred=peer_selector(m["affinity"],l.namespace)
    if not pred:
        return None,None
    selector,key=pred
    nodes=s["nodes"]
    domains={n:v.get(key) for n,v in nodes.items()}
    if not all(isinstance(x,str) and x for x in domains.values()):
        return None,None
    term=m["affinity"]["podAntiAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"][0]
    spec=deployment_manifest(l.raw(j),l.namespace,s["app"])
    labels=spec["template"].get("metadata",{}).get("labels") if spec else None
    desired=unique(re.findall(r"^([1-9]\d*) desired \|",field(dep[1],"Replicas")))
    desired=int(desired) if desired else None
    rs_want=unique(re.findall(r"^\d+ current / ([1-9]\d*) desired$",field(s["owner"][1],"Replicas")))
    if not desired or rs_want!=str(desired) or (m["replicas"] is not None and m["replicas"]!=desired):
        return None,None
    if not isinstance(labels,dict):
        return None,None
    pending=dict(l.facts("pod")).get(s["p"][0],{}).get("labels") or {}
    if any(pending.get(k)!=v for k,v in labels.items()):
        return None,None
    bound=capacity_bound(desired,labels,term["labelSelector"],domains.values())
    table=unique(wide(l,selector))
    if not table:
        return None,None
    basis,peers=table
    placed=[]
    for name,ip,node in peers:
        result=scoped_read(l,{"pods"},name)
        if result is False:
            return None,None
        if not result:
            continue
        r,raw=result
        pod=dict(l.facts("pod")).get(r,{})
        if (name==s["pod"] or node not in nodes or field(raw,"Node").split("/")[0]!=node
                or field(raw,"IP")!=ip or pod.get("status")!="Running" or not pod.get("labels")):
            return None,None
        placed.append(dict(node=node,labels=pod["labels"],ref=r))
    try:
        witnesses=anti_affinity_witnesses([term],nodes,placed,l.namespace)
    except (ValueError,TypeError,KeyError,AttributeError):
        return None,None
    hit=set(witnesses)
    enabled=set(nodes)-s["disabled"]
    if not hit or not enabled or not hit & enabled:
        return None,None
    refs=set(s["refs"])|{dep[0],j,basis}|{r for group in witnesses.values() for r in group}
    certificate=("self_capacity" if bound else "occupied_all" if hit==set(nodes) else "open")
    report=dict(kind="topology",refs=sorted(refs),domains=len(set(domains.values())),desired=desired,
                disabled=len(s["disabled"]),verified_disabled=len(s["disabled"] & hit),
                remaining=len(enabled),verified_remaining=len(enabled & hit),shortfall_lower_bound=bound,
                result=certificate,incident_order="unknown",strict_exclusion=False)
    # Only an explicit witness on a missing domain can change the all-domain test.
    missing=set(domains.values())-{domains[n] for n in hit}
    options=[name for name,ip,n in peers if domains.get(n) in missing and name!=s["pod"]]
    target=unique(options) if len(missing)==1 else None
    if not target or scoped_read(l,{"pods"},target) is not None:
        return report,None
    return report,(basis,target)


def seconds(age):
    return age_bounds(age) if re.fullmatch(r"\d{1,8}s",age or "") else None


def shared_offset(node_raw,table,ns,target):
    """Sensitivity check only. Assume same Pod incarnations and age origin, never assume same clock."""
    sections=node_raw.split("Non-terminated Pods:")
    if len(sections)!=2:
        return None
    body=sections[1].split("Allocated resources:")[0]
    if not re.search(r"(?m)^\s*Namespace\s+Name\s+CPU Requests.*\bAge\s*$",body):
        return None
    lines=[x.split() for x in body.splitlines() if x.split()[:1]==[ns]]
    if any(len(x)<3 for x in lines) or len({x[1] for x in lines})!=len(lines):
        return None
    pods=rows(table,["NAME","READY","STATUS","RESTARTS","AGE"])
    if len(pods)!=len(table.strip().splitlines())-1:
        return None
    diffs=[]
    for line in lines:
        name=line[1]
        p=pods.get(name)
        if name==target or not p or len(p)<5 or p[2:4]!=["Running","0"]:
            continue
        d=gap(seconds(line[-1]),seconds(p[4]))
        if d:
            diffs.append(d)
    if len(diffs)<2:
        return None
    low=max(d[0] for d in diffs)
    high=min(d[1] for d in diffs)
    return dict(anchors=len(diffs),offset=[low,high] if low<=high else None)


def timing(disabled,pending,shift):
    raw=gap(disabled,pending)
    adjusted=gap(raw,shift)
    return dict(raw=raw,aligned=adjusted,naive_order=order(raw,0),
                conditional_order=order(adjusted,0),incident_order="unknown")


def selector_report(l,s):
    raw=s["p"][1]
    sel=displayed_values(raw,"Node-Selectors")
    rs_sel=field(s["owner"][1],"Node-Selectors")
    requirements=label_map(",".join(sel)) if sel else None
    if (not requirements or len(requirements)!=len(",".join(sel).split(","))
            or len(requirements)!=len(rs_sel.split(",")) or requirements!=label_map(rs_sel)):
        return None
    matches={n for n,labels in s["nodes"].items() if all(labels.get(k)==v for k,v in requirements.items())}
    blockers=s["info"]["captured_placement_predicates"]["blocked"]
    if set(s["nodes"])-matches!=set(blockers[SELECTOR]) or not matches or not matches<=s["disabled"]:
        return None
    name=unique(matches)
    histories=[(j,text) for j,a,text in observed(l,"DescribeResource")
               if resource_type(a) in ("node","nodes") and a.get("name")==name and name]
    history=unique(histories)
    report=dict(kind="selector",refs=sorted(s["refs"]),matched=len(matches),disabled=len(s["disabled"]),
                ordinary_taint_blockers=len(blockers[TAINT]),result="matches_disabled",
                transition="unread",incident_order="unknown",strict_exclusion=False)
    if len(histories)>1:
        return dict(report,result="node_unverified",transition="multiple_receipts",
                    refs=sorted(s["refs"]+[j for j,_ in histories]))
    if not history:
        return report
    j,text=history
    state=node_history(text,name)
    labels=label_map(",".join(displayed_values(text,"Labels") or [])) or {}
    if (field(text,"Unschedulable")!="true" or state["status"]!="toward_disabled"
            or any(labels.get(k)!=v for k,v in requirements.items())):
        return dict(report,result="node_unverified",transition=state["status"],refs=sorted(s["refs"]+[j]))
    report.update(transition=state["status"],refs=sorted(s["refs"]+[j]))
    tables=[(ref,tab) for ref,a,tab in observed(l,"GetResources")
            if resource_type(a)=="pods" and a.get("namespace")==l.namespace
            and not any(a.get(k) for k in ("name","label_selector","field_selector","limit"))
            and s["pod"] in inventory(tab)]
    if len(tables)!=1:
        return report
    ref,tab=tables[0]
    pending=pod_age(tab,s["pod"])
    shift=shared_offset(text,tab,l.namespace,s["pod"])
    controller=created(s["owner"][1],l.namespace,s["rs"],s["app"],s["pod"])
    report.update(refs=sorted(report["refs"]+[ref]),shared=shift,
                  controller_gap=gap(controller,pending),failure_gap=gap(failure_age(raw),pending),
                  **timing(state["rows"]["NodeNotSchedulable"],pending,shift and shift["offset"]))
    return report


def evaluate_gap(l):
    s=scope(l)
    if not s:
        return None,None
    if s["other"]==ANTI:
        return topology(l,s)
    return selector_report(l,s),None


def plan(l,reg,mode):
    if mode not in MODES:
        raise ValueError(mode)
    base="defer_history" if mode=="structural" else mode if mode in ("current","direct","selective") else "combined"
    goal,wire=previous(l,reg,base)
    if mode in ("current","direct","combined","selective") or goal not in ("anti_peer","local_evidence","handoff"):
        return goal,wire
    report,next_peer=evaluate_gap(l)
    if not report or report["kind"]!="topology":
        return goal,wire
    if mode!="all_domains" and report["result"]=="self_capacity":
        return "replica_bound",None
    if not wire and next_peer and report["result"]=="open":
        ref,name=next_peer
        return description(l,reg,"excluded_domain","pod",name,ref,
            "Check if required anti-affinity would still block this domain after removing other restrictions.") or (goal,None)
    return goal,wire


def feedback(report):
    """A scoped comparison for the offline ledger. Never rank, submit or infer onset."""
    if not report:
        return None
    result=report["result"]
    note={
        "open":"Partial placement coverage. Check missing topology domains before assessing the effect of enabling nodes.",
        "self_capacity":"Under the active template, enabling every captured node still leaves too few domains for all desired replicas.",
        "occupied_all":"Every captured domain has a verified conflicting peer. Enabling nodes alone leaves the placement conflict in this snapshot.",
        "matches_disabled":"The selector has matching nodes. Every match is currently blocked by the displayed cordon predicate.",
        "node_unverified":"The node description cannot independently verify the captured restriction. Resolve the discrepancy first."
    }[result]
    if result=="matches_disabled":
        if report["ordinary_taint_blockers"]==0:
            note+=" No independently blocking ordinary taint was identified among displayed predicates."
        if report["transition"]=="toward_disabled":
            note+=" A local transition is observed. Do not order the incident using ages from different receipts."
    return dict(refs=report["refs"],finding=note,limit="Snapshot and template only. Initiating change and incident attribution unresolved.")
