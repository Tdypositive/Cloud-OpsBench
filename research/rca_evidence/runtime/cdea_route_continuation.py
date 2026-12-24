"""Conditional CDEA acquisition, never a Service verdict.

A native Service detail followed by an ordinary automatic Deployment
read may expose a concrete, testable difference in target and probe.
Only finish the exact two pending identity checks on a unique Endpoint
when the ordinary planner independently still admits each as its sole
choice. The existing snapshot validators own B/M/L/X.
"""
from dataclasses import dataclass, replace
import re

from asrs_workload import declared_ready_ports, ready_pod, service_port, top_field
from cdea_actions import validated_arguments
from cdea_backend_routes import address, endpoint_list
from cdea_candidate_sets import usable_refs
from cdea_endpoint_discovery import inventory_map
from cdea_selector_context import _labels, _template
from observation_helpers import RESOURCE_NAME, inventory, resource_type, service_arguments

TRIGGER = "conditional_local_route_identity"
DESCRIBE = "DescribeResource"


@dataclass(frozen=True)
class Route:
    app: str
    namespace: str
    address: str
    pod: str
    replica: str
    selector: dict
    template_probe: tuple
    target: tuple
    refs: tuple


def _matching(entry, ns, kinds, name):
    a=entry["args"]
    return (entry["tool"]==DESCRIBE and a.get("namespace")==ns
            and resource_type(service_arguments(a)) in kinds and a.get("name")==name)


def _identity(raw,ns,name):
    return top_field(raw,"Name")==name and top_field(raw,"Namespace")==ns


def _probe(raw):
    ports,ready=declared_ready_ports(raw)
    # Sets alone would collapse duplicate declarations, including sidecars.
    if (len(ports)!=1 or len(ready)!=1
            or len(re.findall(r"(?m)^[ \t]+Port:",raw))!=1
            or len(re.findall(r"(?m)^[ \t]+Readiness:",raw))!=1):
        return None
    probe,=ready
    return probe if 0<probe[0]<=65535 else None


def _wide(ledger,observed,ip,replica):
    wide=[]
    for e in ledger.entries:
        a=e["args"]
        if (e["tool"]!="GetResources" or resource_type(a)!="pods"
                or a.get("namespace")!=ledger.namespace or not a.get("output_wide")
                or a.get("name") or a.get("label_selector") or a.get("field_selector")):
            continue
        if e["step"] not in observed or a.get("output_wide") is not True or a.get("show_labels"):
            return None
        raw=ledger.raw(e["step"])
        table=inventory_map(raw)
        if not table:
            return None
        matches=[pod for pod,(addr,_) in table.items() if addr==ip]
        active=[pod for pod,_ in table.items() if pod.startswith(replica+"-")]
        if len(matches)!=1 or matches!=active or table[matches[0]][1]!="Running":
            return None
        pod=matches[0]
        row=inventory(raw).get(pod)
        if not row or not row["expected"] or row["ready"]!=row["expected"]:
            return None
        wide.append((e["step"],pod))
    return wide[0] if len(wide)==1 else None


def contrast(ledger,read):
    if (not read or read.get("status")!="read" or len(ledger.entries)<3
            or not ledger.namespace or getattr(ledger,"state",{}).get("conflicts")):
        return None
    service,deploy=ledger.entries[-2:]
    sr,dr=service["step"],deploy["step"]
    ns=ledger.namespace
    app=service["args"].get("name")
    observed=usable_refs(ledger)
    if (not isinstance(app,str) or not re.fullmatch(RESOURCE_NAME,app)
            or sr<=0 or dr>=0 or {sr,dr}-observed or read.get("receipt")!=deploy):
        return None
    for row,kinds in ((service,{"services"}),(deploy,{"deployments"})):
        if [e for e in ledger.entries if _matching(e,ns,kinds,app)]!=[row]:
            return None
    raw,template=ledger.raw(sr),ledger.raw(dr)
    if not _identity(raw,ns,app) or not _identity(template,ns,app):
        return None
    selector=_labels(top_field(raw,"Selector") or "")
    labels=_template(template)
    if not selector or labels.get("app")!=app or not selector.items()<=labels.items():
        return None
    service_spec=service_port(raw)
    endpoints=endpoint_list(top_field(raw,"Endpoints"))
    active=re.fullmatch(r"(\S+) \(1/1 replicas created\)",top_field(template,"NewReplicaSet") or "")
    probe=_probe(template)
    if (not service_spec or not probe or len(endpoints)!=1 or not active
            or not re.fullmatch(RESOURCE_NAME,active[1])):
        return None
    public,port,protocol=service_spec
    ip,destination=endpoints[0]
    if (not 0<public<=65535 or destination!=port or (port,protocol)==probe):
        return None
    wide=_wide(ledger,observed,ip,active[1])
    if not wide:
        return None
    ref,pod=wide
    for e in ledger.entries:
        if (_matching(e,ns,{"pods"},pod) or _matching(e,ns,{"replicasets"},active[1])):
            return None
        # A second observed Pod for this app or address makes a singleton
        # comparison unsafe even if the earlier wide table looked unique.
        if (e["step"] in observed and e["tool"]==DESCRIBE and resource_type(e["args"])=="pods"
                and e["args"].get("namespace")==ns
                and address(top_field(ledger.raw(e["step"]),"IP"))==ip):
            return None
    if any((facts.get("labels") or {}).get("app")==app for _,facts in ledger.facts("pod")):
        return None
    return Route(app,ns,ip,pod,active[1],selector,probe,(port,protocol),(ref,sr,dr))


def confirmed_pod(ledger,route,receipt):
    if (not receipt or receipt!=ledger.entries[-1] or receipt["step"]>=0
            or receipt["step"] not in usable_refs(ledger)
            or not _matching(receipt,route.namespace,{"pods"},route.pod)):
        return False
    ref=receipt["step"]
    raw=ledger.raw(ref)
    labels=[r["labels"] for i,r in ledger.facts("pod") if i==ref and r.get("name")==route.pod]
    return bool(_identity(raw,route.namespace,route.pod) and ready_pod(raw)
                and top_field(raw,"Controlled By")=="ReplicaSet/"+route.replica
                and address(top_field(raw,"IP"))==route.address
                and len(labels)==1 and labels[0] and labels[0].get("app")==route.app
                and route.selector.items()<=labels[0].items() and _probe(raw)==route.template_probe)


def readmit(engine,planned,route,kind,basis):
    if not planned or len(planned[1])!=1 or not set(basis)<=usable_refs(engine.ledger):
        return None
    c,=planned[1]
    name=route.pod if kind=="pods" else route.replica
    args=dict(resource_type=kind,namespace=route.namespace,name=name)
    if (c.tool!=DESCRIBE or c.arguments!=args or not c.evidence_refs
            or validated_arguments(DESCRIBE,args,engine.registry,route.namespace)!=args
            or not set(c.evidence_refs)<=usable_refs(engine.ledger)
            or not any(group=={c.signature} for _,group in c.read_groups)
            or engine.proactive_dependency_plan(planned) is not None):
        return None
    refs=tuple(sorted(set(c.evidence_refs)|set(basis)))
    return planned[0],[replace(c,evidence_refs=refs)],list(refs)


def finish(engine,read,remaining_models):
    # This path never initiates a Deployment search. No lookup occurs on
    # a mere name match, incomplete address or otherwise matching route.
    if not hasattr(engine.ledger,"semantic_evaluated"):
        return
    route=contrast(engine.ledger,read)
    if not route:
        return
    basis=route.refs
    for kind in ("pods","replicasets"):
        record=dict(source_step=engine.last_native_ref,trigger=TRIGGER,
                    prerequisite_receipt=basis[-1],route_basis_refs=list(basis),
                    comparison="target_vs_declared_ready_probe_not_request_execution",
                    status="no_admitted_read",read=None)
        engine.records.append(record)
        new=engine._acquire(record,remaining_models,recovery=False,route_input=(route,kind,basis))
        if not new or new.get("status")!="read" or kind!="pods":
            return
        if not confirmed_pod(engine.ledger,route,new.get("receipt")):
            return
        basis+= (new["receipt"]["step"],)
