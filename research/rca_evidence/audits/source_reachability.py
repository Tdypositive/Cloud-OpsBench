"""Offline probes on frozen stopping gaps. Never manufacture an L or X finding."""
from collections import Counter
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import ipaddress
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from adapters import REPO, engine
from advisor_plan import admit_read_batch
from asrs_scheduling import check
from asrs_service_read_equivalence import route_view
from asrs_workload import service_port, top_field
from observation_helpers import action_key, named
from dependency_chain_audit import follow, freeze, restore, owner_probe, locate


def peer_route(raw, ns, app, ip, peer):
    if not route_view(raw,ns,app):
        return None
    try:
        if ipaddress.ip_address(ip).version!=4:
            return None
    except ValueError:
        return None
    route=service_port(raw)
    if not route or route[1:]!=(peer,"TCP") or not all(0<p<=65535 for p in route[:2]):
        return None
    if top_field(raw,"Endpoints")!=f"{ip}:{peer}":
        return None
    return route[0]


def opened(raw,app,ip,port):
    return bool(isinstance(raw,str) and re.fullmatch(
        re.escape(f"{app} ({ip}:{port}) open")+r"\s+Connection Succeeded",raw.strip()))


def reader(ledger,registry,counts):
    def fetch(tool,args,basis):
        key=action_key(tool,args)
        matches=[e for e in ledger.entries if action_key(e["tool"],e["args"])==key]
        if not matches:
            offer=check(tool,args,basis,"Inspect a source for independent context.",
                        "An absent or ambiguous response does not refute a cause.")
            choices,rejected=admit_read_batch([offer],ledger,registry)
            if rejected or len(choices)!=1:
                counts["not_admitted"]+=1
                return None,None
            item,_=next(iter(choices.values()))
            with redirect_stdout(StringIO()):
                output=registry[item.tool]._run(**item.arguments)
            ledger.append(SimpleNamespace(step_id=min(e["step"] for e in ledger.entries)-1,
                action_name=item.tool,action_input=item.arguments,observation=str(output),error=None))
            counts["reads"]+=1
            matches=[ledger.entries[-1]]
        else:
            counts["reuse"]+=1
        if (any(e.get("error") or e["status"]!="observed" for e in matches)
                or len({e["observation_sha256"] for e in matches})!=1):
            return None,None
        ref=matches[-1]["step"]
        return ref,ledger.raw(ref)
    return fetch


def runtime(ledger,registry,lead,info):
    counts=Counter()
    fetch=reader(ledger,registry,counts)
    ns=ledger.namespace
    app=lead.identity.partition("@app/")[2]
    anchor=next(ref for ref in sorted(lead.binding.positive) if named(ledger.raw(ref),ns,app))
    pod=next(ledger.raw(ref) for ref in lead.binding.positive
             if named(ledger.raw(ref),ns,info["pod"]))
    probe=info.get("probe_context",{})
    memory=info.get("memory_context",{})
    result=dict(counts=counts,sandbox_oom=memory.get("sandbox_oom_hint"),
                container_oom=memory.get("container_oom_state_observed"))
    if probe.get("declared_port"):
        peer=probe["declared_port"]
        ip=top_field(pod,"IP")
        result.update(restarted=probe["liveness_killing_observed"],not_ready=probe["captured_not_ready"],
                      timeout=bool(re.search("probe failed: timeout",pod)))
        ref,svc=fetch("DescribeResource",dict(resource_type="services",namespace=ns,name=app),anchor)
        port=peer_route(svc,ns,app,ip,peer)
        result["route"]=("unknown" if not port else "translated" if peer!=port else "same")
        if port:
            _,raw=fetch("CheckServiceConnectivity",dict(namespace=ns,service_name=app,port=port),ref)
            result["open"]=opened(raw,app,ip,port)
            result["response_observed"]=bool(raw)
    for tool in ("GetRecentLogs","GetErrorLogs"):
        _,raw=fetch(tool,dict(namespace=ns,service_name=app),anchor)
        result[tool]=dict(observed=bool(raw),listener_text=bool(raw and re.search(r"listen(?:ing)?\b",raw,re.I)),
                          oom_text=bool(raw and re.search(r"OOMKilled|cgroup.*out of memory",raw,re.I)))
    return result


def age(value):
    if not re.fullmatch(r"(?:[0-9]+[dhms])+",value):
        return None
    return sum(int(n)*{"d":86400,"h":3600,"m":60,"s":1}[u]
               for n,u in re.findall(r"(\d+)([dhms])",value))


def transitions(raw,node):
    events=[]
    for line in raw.splitlines():
        match=re.fullmatch(r"\s*Normal\s+(Node(?:Not)?Schedulable)\s+(\S+)"
           r"(?:\s+\(x\d+ over [^)]+\))?\s+kubelet\s+Node "+re.escape(node)+
           r" status is now: \1\s*",line)
        if match and age(match[2]) is not None:
            events.append((age(match[2]),match[1]))
    return sorted(events)


def placement(ledger,registry,info):
    from asrs_scheduling import CORDON
    counts=Counter()
    fetch=reader(ledger,registry,counts)
    domain=info["placement_domain"]
    cluster=next(e["step"] for e in ledger.entries if e["step"] in domain["refs"]
                 and e["tool"]=="GetClusterConfiguration")
    predicates=info["captured_placement_predicates"]["blocked"]
    # Only a node free of other witnessed restrictions could be released.
    targets=set(predicates[CORDON])-set().union(*(set(v) for k,v in predicates.items() if k!=CORDON))
    pod=next(ledger.raw(ref) for ref in domain["refs"] if named(ledger.raw(ref),ledger.namespace,info["pod"]))
    failed=[age(v) for v in re.findall(r"(?m)^\s*Warning\s+FailedScheduling\s+(\S+)",pod)]
    target_events=[]
    for node in sorted(targets):
        _,raw=fetch("DescribeResource",dict(resource_type="nodes",name=node,namespace=ledger.namespace),cluster)
        if not raw:
            continue
        if node in targets and top_field(raw,"Name")==node and top_field(raw,"Unschedulable")=="true":
            target_events.append(transitions(raw,node))
        counts["node_descriptions"]+=1
        counts["transition_mentions"]+=bool(re.search(
            r"NodeNotSchedulable|NodeSchedulable|NodeControllerEviction|TaintManagerEviction|NodeTaint|TaintAdded|TaintRemoved|NodeLabelChanged",raw,re.I))
        counts["events_none"]+=bool(re.search(r"(?m)^Events:\s*<none>",raw))
        counts["unschedulable_field"]+=bool(re.search(r"(?m)^Unschedulable:",raw))
    return dict(counts=counts,possible_release_nodes=len(targets),
                target_events=target_events,failed_scheduling=failed)


def main():
    findings=[]
    def inspect(r,ledger,registry,evaluate,rows,action,gate):
        follow(r,ledger,registry,evaluate,rows,action,gate)
        lead,info=evaluate()[0]
        if r["final"]=="stalled" and info["validator"]=="snapshot_runtime":
            findings.append((r["path"],"runtime",runtime(ledger,registry,lead,info)))
        if "profile" in r:
            findings.append((r["path"],"placement",placement(ledger,registry,info)))
    with TemporaryDirectory() as folder,engine(REPO) as rt:
        root=Path(folder)
        baseline=freeze(root,rt)
        restore(root/"data",include=lambda p:p.name=="plan.json")
        prior=owner_probe(root,rt,baseline,follow=inspect)
        assert sha256(prior).hexdigest()=="e09b589c3dbaad6feaa095eb2e45e90a7ba18a6f36cc0b0ca5290637bf1d00ee"
        for kind,n in (("runtime",5),("placement",7)):
            selected=[(locate(root/"data"/path),row) for path,k,row in findings if k==kind]
            assert len(selected)==n
            for _,row in selected:
                print("SOURCE",kind,json.dumps(row,sort_keys=True))
            print("SCORE",kind,len(selected),len({case for case,_ in selected}))


if __name__=="__main__":
    main()
