"""Map captured Service endpoint entries to observed verified replicas.

A configured endpoint is not a request trace. Do not change a finding,
dispatch a read, assume listener coverage, or infer missing replicas.
"""
from ipaddress import ip_address

from asrs_scheduling import observed_rows, same_read
from asrs_workload import (app_pods, bound_pod, declared_ready_ports, ready_pod,
                           service_port, top_field)
from cdea_candidate_sets import usable_refs
from observation_helpers import action_key, label_map, named, resource_type, service_arguments


def address(value):
    try:
        return str(ip_address(value))
    except (ValueError, TypeError):
        return None


def endpoint_list(value):
    """Only a complete, unambiguous rendering of numeric endpoint addresses."""
    if value is None or not value.strip() or value.strip()=="<none>":
        return []
    endpoints=[]
    for part in value.split(","):
        host,sep,port=part.strip().rpartition(":")
        if host.startswith("[") and host.endswith("]"):
            host=host[1:-1]
        elif ":" in host:
            return []
        ip=address(host)
        if not sep or not ip or not port.isascii() or not port.isdigit() or len(port)>5:
            return []
        n=int(port)
        if not 1<=n<=65535:
            return []
        endpoints.append((ip,n))
    return endpoints if len(set(endpoints))==len(endpoints) else []


def predicate_distinctions(matched):
    """Report only verified mixed values, never extrapolate to all endpoints."""
    rows=[]
    for name,field in (("selector_match","selector_matches"),
                       ("target_port_vs_ready_probe","ready_probe_port_matches"),
                       ("protocol_vs_ready_probe","ready_probe_protocol_matches")):
        yes=[x for x in matched if x[field] is True]
        no=[x for x in matched if x[field] is False]
        if not yes or not no:
            continue
        rows.append(dict(predicate=name,pattern="mixed_across_bound_backends",
                         matching=[x["pod"] for x in yes[:3]],
                         different=[x["pod"] for x in no[:3]],
                         refs=sorted({r for x in yes[:3]+no[:3] for r in x["refs"]})))
    return rows


def backend_routes(ledger, *, private_join=False):
    observed=usable_refs(ledger)
    rows=[(entry, raw) for entry,raw in observed_rows(ledger) if entry["step"] in observed]
    ns=ledger.namespace
    canonical={}
    provenance={}
    pod_addresses={}
    services=set()
    for e,raw in rows:
        args=e["args"]
        compare_args=service_arguments(args) if e["tool"]=="DescribeResource" else args
        identity=(action_key(e["tool"],compare_args),e["observation_sha256"])
        canonical[e["step"]]=provenance.setdefault(identity,e["step"])
        name=args.get("name")
        if (e["tool"]!="DescribeResource" or args.get("namespace")!=ns
                or not isinstance(name,str) or not named(raw,ns,name)):
            continue
        kind=resource_type(service_arguments(args))
        if kind=="pods" and (ip:=address(top_field(raw,"IP"))):
            pod_addresses.setdefault(ip,set()).add(name)
        if kind=="services":
            services.add(name)
    found={}
    for app in sorted(services):
        replicas=app_pods(ledger,app,state="Running")
        if len(replicas)<(1 if private_join else 2):
            continue
        # Include malformed/conflicting responses for the same named
        # scoped request when deciding whether the Service is stable.
        service_ref,service=same_read([(e["step"],raw) for e,raw in rows
            if e["tool"]=="DescribeResource" and e["args"].get("namespace")==ns
            and e["args"].get("name")==app
            and service_arguments(e["args"]).get("resource_type")=="services"])
        if not service or not named(service,ns,app):
            continue
        route=service_port(service)
        endpoints=endpoint_list(top_field(service,"Endpoints"))
        selector=label_map(top_field(service,"Selector") or "")
        if not route or not endpoints or not selector:
            continue
        _,target_port,protocol=route
        bound={}
        for name in replicas:
            b,pod=bound_pod(ledger,app,name,rows,{})
            if (b.verdict!="supported" or not b.positive
                    or not b.positive<=observed or not ready_pod(pod)):
                continue
            ip=address(top_field(pod,"IP"))
            if not ip or pod_addresses.get(ip)!={name}:
                continue
            # Use the validated multi-line Pod label extraction.
            matches=[f["labels"] for ref,f in ledger.facts("pod") if ref in b.positive
                     and f["name"]==name]
            if matches and all(value==matches[0] for value in matches):
                labels=matches[0] or {}
            else:
                labels=None
            ports,probe=declared_ready_ports(pod)
            ready_port,ready_protocol=next(iter(probe)) if len(ports)==len(probe)==1 else (None,None)
            bound[ip]=dict(pod=name,refs=sorted({canonical[r] for r in b.positive}),
                           selector_matches=(all(labels.get(k)==v for k,v in selector.items())
                                             if labels is not None else "unverified"),
                           ready_probe_port_matches=(ready_port==target_port if ready_port is not None else "unverified"),
                           ready_probe_protocol_matches=(ready_protocol==protocol if ready_protocol is not None
                                                         else "unverified"))
        matched=[bound[ip] for ip,port in endpoints if port==target_port and ip in bound]
        if not matched:
            continue
        matched.sort(key=lambda row:row["pod"])
        found["app/"+app]=dict(service_ref=canonical[service_ref],
             captured_endpoint_count=len(endpoints),matched_endpoint_count=len(matched),
             unmatched_endpoint_count=len(endpoints)-len(matched),
             inspected_backends=matched[:6],omitted_inspected_backends=max(0,len(matched)-6),
             predicate_distinctions=predicate_distinctions(matched),
             request_execution="unverified",listener_inventory="unverified",
             global_exclusion="not_inferred")
        if private_join:
            found["app/"+app]["unmatched_target_addresses"]=sorted(
                {ip for ip,port in endpoints if port==target_port and ip not in bound})
    return found


def route_delta(current, previous, limit=2):
    changed=[k for k in sorted(current) if current[k]!=previous.get(k)][:limit]
    withdrawn=sorted(set(previous)-set(current))[:limit]
    state=dict(previous)
    for key in withdrawn:
        state.pop(key)
    for key in changed:
        state[key]=current[key]
    return dict(changed=[dict(app=k,**current[k]) for k in changed],
                withdrawn=withdrawn,withdrawal_means="earlier_endpoint_mapping_no_longer_verified"),state

def endpoint_read_effect(previous, current, receipt, pod):
    """Distinguish mere mapping progress from new local comparative evidence."""
    result=dict(status="no_new_backend_binding",receipt_ref=receipt.get("step"),
                new_local_predicates=[],request_linkage="unverified",
                scope="captured_backend_configuration_not_path_or_causal_acceptance")
    if receipt.get("status")!="observed" or receipt.get("error"):
        return dict(result,status="unavailable")
    ref=receipt["step"]
    rows=[]
    for app, after in current.items():
        before=previous.get(app)
        if not before or before["service_ref"]!=after["service_ref"]:
            continue
        chosen=[b for b in after["inspected_backends"] if b["pod"]==pod and ref in b["refs"]]
        if not chosen or any(b["pod"]==pod for b in before["inspected_backends"]):
            continue
        old={r["predicate"] for r in before["predicate_distinctions"]}
        predicates=[r["predicate"] for r in after["predicate_distinctions"]
                    if r["predicate"] not in old and ref in r["refs"]
                    and pod in r["matching"]+r["different"]]
        rows.append((app,predicates))
    if len(rows)==1:
        app,predicates=rows[0]
        return dict(result,app=app,new_local_predicates=predicates,
                    status="new_replica_local_contrast" if predicates else "mapping_only")
    return result
