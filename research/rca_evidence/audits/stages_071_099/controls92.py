"""Finite checks and constructed raw observations. No benchmark edits."""
from collections import Counter
from itertools import permutations, product
import json
from types import SimpleNamespace as NS

from asrs_scheduling import CORDON_TAINT
from cdea_quiet_placement import PlacementLedger
from controller87 import need
from discriminate90 import topology, evaluate_gap, scope
from placement_notice91 import compact
from placement_sets92 import compare, packet
from test_discriminate90 import setup_topology

AXES = ("cordon","selector","ordinary_taint")
# Bits denote a failure of C, S or T. Codes are fixture inputs only.
C,S,T = 1,2,4


def oracle(bits):
    """Try each subset and count passing rows, without consulting the proposed method."""
    passing = {mask:sum((x & ~mask)==0 for x in bits) for mask in range(8)}
    if passing[0]:
        return None
    minimal = [m for m in range(1,8) if passing[m] and
               all(not passing[m ^ i] for i in (1,2,4) if m&i)]
    return dict(nodes=len(bits),blocked={a:sum(bool(x & (1<<i)) for x in bits) for i,a in enumerate(AXES)},
                alone={a:passing[1<<i] for i,a in enumerate(AXES)},
                minimal=sorted(sorted(a for i,a in enumerate(AXES) if m&(1<<i)) for m in minimal))


def grid():
    stats=Counter()
    for bits in product(range(8),repeat=4):
        expected=oracle(bits)
        stats["covered" if expected else "already_clear"]+=1
        if expected and not any(expected["alone"].values()):
            stats["joint_only"]+=1
        for axes in permutations(AXES):
            observed=compare(range(4),{k:{n for n,x in enumerate(bits) if x & (1<<AXES.index(k))}
                                       for k in axes})
            need(expected==observed,"Set comparison disagrees with enumeration")
            stats["order_checks"]+=1
    return dict(stats)


def synthetic(ledger,bits,reported,reverse=False,defect=None):
    names=["alpha","beta","delta","gamma"] if not reverse else ["z","x","w","a"]
    app="first" if not reverse else "second"
    namespace=ledger.namespace
    def add(tool,text,**args):
        ledger.append(NS(step_id=len(ledger.steps)+1,action_type="tool",action_name=tool,
                         action_input=args,observation=text,error=None))
    def desc(kind,name,body):
        desc_ns="" if kind=="nodes" else "Namespace: "+namespace+"\n"
        add("DescribeResource","Name: "+name+"\n"+desc_ns+body,
            name=name,resource_type=kind,**({} if not desc_ns else {"namespace":namespace}))
    taint="dedicated: other" if defect=="key" else "dedicated: yes"
    clauses={C:"node(s) were unschedulable",S:"node(s) didn't match Pod's node affinity/selector",
             T:"node(s) had untolerated taint {"+taint+"}"}
    counts=Counter(reported)
    reasons=[str(v)+" "+clauses[k] for k,v in counts.items()]
    if defect=="unknown":
        reasons.append("1 Insufficient cpu")
    if reverse:
        reasons.reverse()
    pod=("Status: Pending\nNode: <none>\nControlled By: ReplicaSet/r\nLabels: app="+app+
         "\nNode-Selectors: zone=blue\nTolerations: <none>\nEvents:\n"
         "  Warning FailedScheduling 1s default-scheduler 0/4 nodes are available: "+", ".join(reasons)+".\n")
    if defect=="missing":
        pod=pod.replace("Tolerations: <none>\n","")
    if defect=="tolerated":
        pod=pod.replace("<none>\nEvents:","dedicated:NoSchedule op=Exists\nEvents:")
    desc("pod","pending",pod)
    nodes=[]
    for n,x in zip(names,bits,strict=True):
        taints=([CORDON_TAINT+":NoSchedule"] if x&C else [])+(["dedicated=yes:NoSchedule"] if x&T else [])
        nodes.append(dict(name=n,labels={"zone":"red" if x&S else "blue"},status="Ready",taints=taints))
    if defect=="not_ready":
        nodes[0]["status"]="Unknown"
    if defect=="duplicate":
        nodes[1]["name"]=nodes[0]["name"]
    add("GetClusterConfiguration",json.dumps(dict(node_count=4,nodes=nodes[::-1] if reverse else nodes)))
    desc("replicaset","r","Controlled By: Deployment/"+app+"\n  Node-Selectors: zone="+
         ("red" if defect=="owner" else "blue")+"\n")
    if bits[0]&C:
        n=names[0]
        desc("nodes",n,"Labels: zone="+nodes[0]["labels"]["zone"]+"\nTaints: "+
             "\n   ".join(nodes[0]["taints"])+"\nUnschedulable: "+
             ("false" if defect=="opposite" else "true")+"\nEvents:\n"+
             f"  Normal NodeSchedulable 25s kubelet Node {n} status is now: NodeSchedulable\n"+
             f"  Normal NodeNotSchedulable 3s kubelet Node {n} status is now: NodeNotSchedulable\n")
    return ledger


def controls(rt,rules):
    cases=[
        ("selector_only",[S]*4,[S]*4), ("taint_only",[T]*4,[T]*4),
        ("cordon_only",[C]*4,[C]*4),
        ("cordon_or_selector",[C,S,S,S],[C,S,S,S]),
        ("cordon_also_fails_selector",[C|S,S,S,S],[C,S,S,S]),
        ("taint_or_selector",[T,S,S,S],[T,S,S,S]),
        ("taint_also_fails_selector",[T|S,S,S,S],[T,S,S,S]),
        ("cordon_or_taint",[C,T,T,T],[C,T,T,T]),
        ("each_works",[C,T,S,S],[C,T,S,S]),
        ("joint_required",[C|S,C|S,C|S,C|S],[C,C,S,S]),
        ("three_joint_pairs",[C|S,C|T,S|T,C|T],[C,T,S,C])]
    out=[]
    for name,bits,reps in cases:
        for reverse in (False,True):
            l=synthetic(PlacementLedger("ns" if not reverse else "other",rt.component,rules),bits,reps,reverse)
            new=packet(l,True)
            need(new and all(new[k]==v for k,v in oracle(bits).items()),"Raw comparison failed "+name)
            r,_=evaluate_gap(l)
            legacy=compact(r,len(scope(l)["nodes"]),scope(l)["p"][0]) if r else None
            item=dict(case=name,inputs=bits,event=reps,legacy=r["result"] if legacy else None,new=new)
            if reverse:
                need(out[-1]==item,"Name or order changed analysis")
            else:
                out.append(item)
    errors={}
    for defect in ("key","unknown","missing","tolerated","not_ready","duplicate","owner","opposite","count"):
        bits=[C,T,S,S]
        reps=[C,T,S,S] if defect!="count" else [C,T,T,S]
        l=synthetic(PlacementLedger("ns",rt.component,rules),bits,reps,defect=defect)
        need(not packet(l,True),"Unsupported assignment "+defect)
        errors[defect]="abstain"
    # Isolate the phase 90 topology subroutine; no inference from absence of a peer.
    anti={}
    for case in ("self","partial","occupied","different_label","moved","missing_domain"):
        l,s,describe=setup_topology(case=="self")
        if case=="missing_domain":
            s["nodes"]["y"]={}
        if case in ("occupied","different_label","moved"):
            node="x" if case=="moved" else "y"
            label="else" if case=="different_label" else "p"
            describe("pods","b",f"IP: 10.0.0.2\nNode: {node}\nStatus: Running\nLabels: group={label}")
        r,_=topology(l,s)
        anti[case]=r["result"] if r else None
        need(bool(r and compact(r,2,1))==(case in ("self","occupied")),"Topology overreach")
    return dict(grid=grid(),raw=out,variants_per_case=2,invalid=errors,topology=anti)
