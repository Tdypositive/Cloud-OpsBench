"""Continue only a concrete, current Service selector comparison.

The template discrepancy motivates a scoped read; it cannot establish
Pod ownership, actual route failure, or a stopping decision.
"""
import re
from asrs_workload import ready_pod, service_inventory_refs
from cdea_selector_context import _field, _labels, _template, selector_context
from observation_helpers import RESOURCE_NAME, inventory, action_key, service_arguments
from cdea_actions import validated_arguments


def finish(acquisition, read, remaining_models):
    """Re-admit each read from observed inputs; never submit or make a verdict."""
    l=acquisition.ledger
    ns=l.namespace
    def conflicting():
        return bool(l.state.get("conflicts") or l.state.get("conflicting_pods") or
            any(c["verdict"]=="conflict" for q in l.state["Q"].values()
                for c in q["conditions"].values()))
    def observed():
        return {e["step"] for e in l.entries if e["status"]=="observed" and not e.get("error")}
    def stop(reason):
        return dict(reason=reason,rem=[])
    if (not hasattr(l,"semantic_evaluated") or len(l.entries)<2 or not read or
        read.get("status")!="read" or read.get("receipt")!=l.entries[-1] or conflicting()):
        return stop("anchor_not_current_or_conflict")
    svc,dep=l.entries[-2:]
    app=svc["args"].get("name")
    def same(kind,name):
        return dict(resource_type=kind,namespace=ns,name=name)
    if (not isinstance(app,str) or svc["step"]<=0 or dep["step"]>=0 or
        svc["tool"]!=dep["tool"] or dep["tool"]!="DescribeResource" or
        service_arguments(svc["args"])!=same("services",app) or dep["args"]!=same("deployments",app) or
        {svc["step"],dep["step"]}-observed() or
        any(sum(e["tool"]=="DescribeResource" and service_arguments(e["args"])==service_arguments(a) for e in l.entries)!=1
            for a in (svc["args"],dep["args"]))):
        return stop("service_deployment_prefix_not_exact")
    hints=selector_context(l,[dict(ref=dep["step"],tool=dep["tool"],effect={"outcome":"comparison_input_change"})],observed())
    if len(hints)!=1 or (hints[0]["service_ref"],hints[0]["template_ref"])!=(svc["step"],dep["step"]):
        return stop("no_unique_existing_selector_hint")
    dep_raw=l.raw(dep["step"])
    active=re.fullmatch(r"("+RESOURCE_NAME+r") \(1/1 replicas created\)",_field(dep_raw,"NewReplicaSet") or "")
    ds=_labels(_field(dep_raw,"Selector") or "")
    if not active or not ds or not ds.items()<=_template(dep_raw).items():
        return stop("no_single_displayed_active_workload")
    replica=active[1]
    inventory_basis=set(service_inventory_refs(l,app))
    if len(inventory_basis)!=1 or not inventory_basis<=observed():
        return stop("inventory_anchor_not_unique")
    refs={svc["step"],dep["step"]}|inventory_basis
    accepted=[]
    def follow(tool,args,stage):
        if not refs<=observed() or conflicting():
            return None
        p,_=acquisition._plan()
        if not p or len(p[1])!=1:
            return None
        c,=p[1]
        canonical=validated_arguments(tool,args,acquisition.registry,ns)
        why=dict(exact=c.tool==tool and c.arguments==canonical,
                 basis=bool(c.evidence_refs) and set(c.evidence_refs)<=refs,
                 singleton=any(group=={c.signature} for _,group in c.read_groups),
                 scoped_schema=canonical is not None,
                 fresh=not any(action_key(e["tool"],v)==action_key(tool,canonical or args) for e in l.entries
                   if (v:=validated_arguments(e["tool"],e["args"],acquisition.registry,ns)) is not None),
                 no_priority_override=acquisition.proactive_dependency_plan(p) is None)
        if not all(why.values()):
            return None
        r=dict(trigger="scoped_selector_chain",stage=stage,basis_refs=sorted(refs),status="not_read",
               source_step=svc["step"],
               acquisition_scope="selector_comparison_prerequisite_not_causal_proof",
               selected_basis=dict(basis_refs=sorted(refs), role="scoped_selector_comparison_input"))
        acquisition.records.append(r)
        got=acquisition._dispatch(r,remaining_models,dict(tool=tool,arguments=canonical))
        if not got or got["status"]!="read":
            return None
        e=got["receipt"]
        assert e==l.entries[-1] and e["step"]<0
        accepted.append(stage)
        r.update(status=e["status"],read=got)
        if e["step"] not in observed() or conflicting():
            return None
        refs.add(e["step"])
        return l.raw(e["step"])
    table=follow("GetResources",dict(resource_type="pods",namespace=ns),"pod_inventory")
    if table is None:
        return dict(reason="pod_inventory_not_admitted_or_observed",rem=accepted)
    rows=inventory(table)
    picks=[name for name in rows if name.startswith(replica+"-")]
    if len(picks)!=1 or not re.fullmatch(RESOURCE_NAME,picks[0]):
        return dict(reason="active_pod_not_unique",rem=accepted)
    pod,=picks
    raw=follow("DescribeResource",same("pods",pod),"pod_detail")
    if raw is None:
        return dict(reason="pod_detail_not_admitted_or_observed",rem=accepted)
    sel=_labels(_field(l.raw(svc["step"]),"Selector") or "")
    labels=[p["labels"] for i,p in l.facts("pod") if i==l.entries[-1]["step"] and p["name"]==pod]
    if ((_field(raw,"Name"),_field(raw,"Namespace"))!=(pod,ns) or
        _field(raw,"Controlled By")!="ReplicaSet/"+replica or not ready_pod(raw) or
        len(labels)!=1 or not labels[0] or not sel or sel.items()<=labels[0].items()):
        return dict(reason="no_relevant_pod_difference",rem=accepted)
    last=follow("DescribeResource",same("replicasets",replica),"replicaset_detail")
    return dict(reason="complete_native_verifier_owns_verdict" if last is not None
                else "replicaset_not_admitted_or_observed",rem=accepted)

