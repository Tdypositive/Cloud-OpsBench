"""Scoped scheduling questions for offline CDEA replay. No label, score or draft access."""
import re

from asrs_scheduling import ANTI, SELECTOR, TAINT
from cdea_node_probe import age_bounds, node_history
from contrast89 import plan as previous
from cdea_scoped_checks import description, observed, unique
from cdea_topology import capacity_bound as capacity_bound, scope, topology
from observation_helpers import field, inventory, label_map, resource_type, rows
from placement_observations import displayed_values
from placement_timing83 import failure_age, order
from placement_window84 import created, gap, pod_age

MODES=("current","direct","combined","selective","all_domains","targeted","structural")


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
