"""Resolve service reads from a bound peer. No attribution or stop authority."""
import ipaddress
from asrs_service_read_equivalence import route_view, same_service_route_read
from asrs_workload import service_port, top_field
from asrs_scheduling import check
from observation_helpers import named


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


def parameter_input(ledger, candidate, info):
    """None keeps the original plan. An empty list blocks an unresolved mapping."""
    effects=info.get("probe_context",{}).get("port_effect_candidates",())
    offers=info.get("next_checks",())
    if (len(effects)!=1 or len(offers)!=1 or offers[0].get("tool")!="CheckServiceConnectivity"
            or info.get("advisor_read_batch") or "advisor_read_alternatives" in info):
        return None
    effect=effects[0]
    args=offers[0]["arguments"]
    app=args.get("service_name")
    ns=ledger.namespace
    peer=effect["working_candidate_port"]
    basis=offers[0]["basis"]
    if (not app or args.get("namespace")!=ns or args.get("port")!=peer
            or candidate.identity!=effect["cause"]+"@app/"+app
            or basis not in candidate.binding.positive or not named(ledger.raw(basis),ns,app)):
        return []
    rows=[]
    for entry in ledger.entries:
        a=entry["args"]
        if (entry["tool"]=="DescribeResource" and a.get("namespace")==ns
                and a.get("name")==app and a.get("resource_type") in {"service","services","svc"}):
            if entry["status"]!="observed" or entry.get("error"):
                return []
            rows.append((entry["step"],ledger.raw(entry["step"])))
    if not rows:
        return [check("DescribeResource",dict(namespace=ns,name=app,resource_type="services"),basis,
            "Bind the exposed service port to the observed peer endpoint.",
            "Missing or ambiguous routes cannot establish the test parameter.")]
    ref,raw=same_service_route_read(rows,ns,app)
    port=peer_route(raw,ns,app,effect["pod_ip"],peer)
    if port is None:
        return []
    if port==peer:
        return [dict(offers[0],basis=ref)]
    return [check("CheckServiceConnectivity",dict(args,port=port),ref,
        "Test the mapped service port for TCP reachability only.",
        "Failure or a missing capture cannot establish listener absence.")]


def resolve_inputs(ledger,candidate,info):
    """Return a planning view only. Never mutate the evidence or ASRS verdicts."""
    resolved=parameter_input(ledger,candidate,info)
    if resolved is None:
        return info
    if not resolved:
        return dict(info,read_goal_kind="context_only",next_checks=[])
    old=info["next_checks"][0]
    if (resolved[0]["tool"],resolved[0]["arguments"])!=(old["tool"],old["arguments"]):
        return dict(info,read_goal_kind="context_only",next_checks=resolved)
    return dict(info,next_checks=resolved)
