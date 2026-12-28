"""Validate observed kube-proxy process state separately from route attribution."""
import re

from asrs_component_effect import state
from asrs_decision import Candidate, Finding
from asrs_scheduling import observed_rows
from observation_helpers import RESOURCE_NAME

CAUSE = "kube_proxy_unavailable"
SERVICE = "kube-proxy"


def scoped_probe(raw, args, namespace):
    """Read only a complete, scoped multi-node native probe; no cache access."""
    service = args.get("service_name")
    port = args.get("port")
    if (args.get("namespace") != namespace or not isinstance(service, str)
            or not re.fullmatch(RESOURCE_NAME, service)
            or type(port) is not int or not 1 <= port <= 65535):
        return {}
    lines = raw.splitlines()
    if not lines or lines[0] != f"=== Service {service}:{port} Connectivity test report ===":
        return {}
    results = {}
    current = None
    body = []
    def finish():
        if current is None or current in results or len(body) < 2:
            return False
        outcome = body[-1]
        if outcome not in {"Connection Succeeded", "Connection Failed"} or any(
                value in {"Connection Succeeded", "Connection Failed"} for value in body[:-1]):
            return False
        if outcome == "Connection Succeeded":
            expected = r"(?:" + re.escape(service) + r"\s+)?\((?:[0-9]{1,3}\.){3}[0-9]{1,3}:" + str(port) + r"\) open"
            if not any(re.fullmatch(expected, value) for value in body[:-1]):
                return False
        results[current] = outcome
        return True
    for line in lines[1:]:
        if not line.strip():
            continue
        if line.startswith("Debug Pod"):
            if current is not None and not finish():
                return {}
            match = re.fullmatch(r"Debug Pod test results deployed on ([a-zA-Z0-9.-]+):\s*(.*)", line)
            if not match or not re.fullmatch(RESOURCE_NAME, match[1]):
                return {}
            current, body = match[1], [match[2]] if match[2] else []
        elif current is None:
            return {}
        else:
            body.append(line.strip())
    return results if finish() and len(results) >= 2 else {}


def candidate(ledger, proposal):
    target = proposal["fault_object"]
    ident = f"{CAUSE}@{target}"
    info = dict(validator="snapshot_component", link_scope="captured_proxy_process_and_service_probe",
        coverage="unverified", next_checks=[],
        coverage_limits=["request_path_unverified", "complete_component_and_network_exclusion_unverified"])
    b = m = l = x = Finding()
    if not target.startswith("node/") or not re.fullmatch(RESOURCE_NAME, target[5:]):
        return Candidate(ident,"snapshot",b,m,l,x), info
    node = target[5:]
    refs = {"running": set(), "stopped": set()}
    probes = {}
    for e, raw in observed_rows(ledger):
        args = e["args"]
        if e["tool"] == "CheckNodeServiceStatus" and args.get("node_name") == node and args.get("service_name") == SERVICE:
            status = state(raw,node,SERVICE)
            if status:
                refs[status].add(e["step"])
        elif e["tool"] == "CheckServiceConnectivity":
            rows = scoped_probe(raw,args,ledger.namespace)
            if node in rows:
                peers = frozenset(n for n,outcome in rows.items() if n != node and outcome == "Connection Succeeded")
                probes.setdefault((args["service_name"],args["port"]),[]).append((e["step"],rows[node],peers))
    bound = refs["running"] | refs["stopped"]
    if bound:
        b = Finding(positive=frozenset(bound))
    if refs["running"] and refs["stopped"]:
        m = Finding(source_conflicts=frozenset(bound))
    elif refs["stopped"]:
        m = Finding(positive=frozenset(refs["stopped"]))
    elif refs["running"]:
        m = Finding(negative=frozenset(refs["running"]))
    contrasts = []
    if refs["stopped"] and not refs["running"]:
        for (service,port), group in sorted(probes.items()):
            if all(status == "Connection Failed" and peers for _,status,peers in group):
                contrasts.append(dict(service=service,port=port,observation_refs=sorted(ref for ref,_,_ in group)))
    info.update(instance_states=sorted(key for key,read_refs in refs.items() if read_refs),
        proxy_probe_contrasts=contrasts,
        proxy_probe_refs=sorted({r for value in contrasts for r in value["observation_refs"]}),
        link_limit="direct_endpoint_vs_service_ip_not_verified")
    # Captured cross-node Service access is relevant, not a proof of observed
    # proxy rule programming, execution path, or same-node direct backend reachability.
    return Candidate(ident,"snapshot",b,m,l,x), info
