"""Snapshot workload validators over recorded observations only.

Service linkage is local route configuration/endpoint impact, not a proven
request failure. Native connectivity cache misses are indistinguishable from
negative returns and never certify L. Startup linkage is the captured current
container waiting state, not the duration of a registry outage.
"""
import re
from urllib.parse import urlsplit

from asrs_decision import Candidate, Finding
from asrs_competitors import exclusion
from asrs_service_read_equivalence import same_service_route_read
from observation_helpers import field, named, label_map
from evidence_ledger import deployment_manifest
from asrs_scheduling import observed_rows, descriptions, same_read, check

SELECTOR = "service_selector_mismatch"
PORT = "service_port_mapping_mismatch"
PROTOCOL = "service_protocol_mismatch"
SERVICE_CAUSES = frozenset({SELECTOR, PORT, PROTOCOL})
DNS = "image_registry_dns_failure"
IMAGE = "incorrect_image_reference"
PULL_SECRET = "missing_image_pull_secret"
STARTUP_CAUSES = frozenset({DNS, IMAGE, PULL_SECRET})


def top_field(raw, key):
    """Distinguish an empty displayed field from a missing field."""
    matches = re.findall(rf"(?m)^{re.escape(key)}:[ \t]*([^\r\n]*)$", raw)
    return matches[0].strip() if len(matches) == 1 else None


def app_pods(ledger, app, *, state):
    return sorted({pod["name"] for _, pod in ledger.facts("pod")
                   if (pod.get("labels") or {}).get("app") == app and pod["status"] == state})


def service_inventory_refs(ledger, app):
    """An exact scoped Service inventory row is a read anchor, not ownership.

    A Service name can nominate a same-name Deployment for investigation.
    Require a real displayed Service table and a unique matching row; never
    infer a backend from the draft, a log mention, or a Pod name prefix.
    """
    from observation_helpers import RESOURCE_NAME
    if not re.fullmatch(RESOURCE_NAME,app):
        return []
    refs=[]
    for e,raw in observed_rows(ledger):
        args=e["args"]
        if (e["tool"]!="GetResources" or args.get("namespace")!=ledger.namespace
                or args.get("resource_type") not in {"service","services","svc"}
                or args.get("name") not in (None,"",app)):
            continue
        lines=raw.splitlines()
        if not lines or lines[0].split()[:3]!=["NAME","TYPE","CLUSTER-IP"]:
            continue
        matches=[parts for line in lines[1:] if (parts:=line.split()) and parts[0]==app]
        if (len(matches)==1 and len(matches[0])>=6
                and matches[0][1] in {"ClusterIP","NodePort","LoadBalancer","ExternalName"}):
            refs.append(e["step"])
    return sorted(refs)


def discover_pod_checks(ledger, app, info, *, additional_read_anchors=()):
    """Discover a possible Pod identity, never establish ownership by name.

    Start only from an admitted same-namespace resource observation. The
    active ReplicaSet prefix filters the displayed inventory to read targets;
    every subsequent positive B finding still requires actual Pod labels,
    ReplicaSet ownership, and Deployment active-set binding.
    """
    from observation_helpers import RESOURCE_NAME, inventory, resource_type, rows as table_rows
    if not re.fullmatch(RESOURCE_NAME, app):
        return
    ns = ledger.namespace
    observed = observed_rows(ledger)
    deployments = descriptions(observed, ns, "deployments", app)
    dep_ref, dep = same_read(deployments)
    offers = []
    if deployments:
        if not dep or not named(dep, ns, app):
            return
        active = (top_field(dep, "NewReplicaSet") or "").split()
        if not active or not re.fullmatch(RESOURCE_NAME, active[0]):
            return
        replica = active[0]
        # No retry of absent/malformed or contradictory inventory results.
        attempts = [e for e in ledger.entries if e["tool"] == "GetResources"
                    and resource_type(e["args"]) == "pods" and e["args"].get("namespace") == ns
                    and not e["args"].get("name") and not e["args"].get("label_selector")]
        if not attempts:
            offers = [check("GetResources", {"resource_type":"pods","namespace":ns}, dep_ref,
                "The displayed Pod inventory contains an active ReplicaSet candidate.",
                "The displayed inventory does not identify an active ReplicaSet candidate.")]
        else:
            inventories = [(e["step"], raw) for e, raw in observed
                           if e["step"] in {a["step"] for a in attempts}]
            pod_ref, raw = same_read(inventories)
            if raw is None or len(inventories) != len(attempts):
                return
            targets = [name for name in inventory(raw) if name.startswith(replica + "-")]
            if len(targets) != 1:
                return
            name, = targets
            offers = [check("DescribeResource", {"resource_type":"pods","namespace":ns,"name":name}, pod_ref,
                "The exact observed Pod identifies the active workload and a relevant state.",
                "The Pod does not bind the active workload or relevant state.")]
    else:
        # A deployment inventory row is an exact identity anchor.
        # A same-name Service is only a discovery hypothesis, not a binding.
        refs = list(additional_read_anchors)
        for e, raw in observed:
            args = e["args"]
            if args.get("namespace") != ns:
                continue
            if (e["tool"] == "GetResources" and resource_type(args) == "deployments"
                    and not args.get("name") and not args.get("label_selector")
                    and app in table_rows(raw, ["NAME", "READY"])):
                refs.append(e["step"])
            elif (e["tool"] == "DescribeResource" and resource_type(args) in {"service","services","svc"}
                  and args.get("name") == app and named(raw, ns, app)):
                refs.append(e["step"])
        if refs:
            offers = [check("DescribeResource", {"resource_type":"deployments","namespace":ns,"name":app}, min(refs),
                "The observed name identifies a Deployment and its active ReplicaSet.",
                "The Deployment observation does not identify that active workload.")]
    if offers:
        info["graded_binding_next_checks"] = offers
        info["graded_binding_obligations"] = ["B"]
        info["binding_discovery_scope"] = "observed_identity_read_only_not_owner_binding"


def bound_pod(ledger, app, name, rows, info):
    ns = ledger.namespace
    reads = descriptions(rows, ns, "pods", name)
    pod_ref, pod = same_read(reads)
    if not pod or not named(pod, ns, name):
        return Finding(source_conflicts=frozenset(ref for ref, _ in reads)) if len(reads) > 1 else Finding(), None
    owner = field(pod, "Controlled By")
    if not owner.startswith("ReplicaSet/"):
        return Finding(), None
    replica = owner.split("/", 1)[1]
    rs_reads = descriptions(rows, ns, "replicasets", replica)
    rs_ref, rs = same_read(rs_reads)
    if not rs_reads:
        info["next_checks"] = [check("DescribeResource", {"resource_type": "replicaset", "name": replica, "namespace": ns},
                                    pod_ref, "The ReplicaSet is owned by the intended application.",
                                    "The ReplicaSet does not bind the application.")]
        info["next_check_obligations"] = ["B"]
        return Finding(), None
    if not rs:
        return Finding(source_conflicts=frozenset(ref for ref, _ in rs_reads)), None
    if not named(rs, ns, replica) or field(rs, "Controlled By") != "Deployment/" + app:
        return Finding(), None
    ds = descriptions(rows, ns, "deployments", app)
    dep_ref, dep = same_read(ds)
    if not ds:
        info["next_checks"] = [check("DescribeResource", {"resource_type": "deployment", "name": app, "namespace": ns},
                                    rs_ref, "The observed ReplicaSet is active for the intended application.",
                                    "The Deployment does not identify this as the active ReplicaSet.")]
        info["next_check_obligations"] = ["B"]
        return Finding(), None
    if not dep:
        return Finding(source_conflicts=frozenset(ref for ref, _ in ds)), None
    if not named(dep, ns, app) or field(dep, "NewReplicaSet").split()[:1] != [replica]:
        return Finding(), None
    refs = frozenset({pod_ref, rs_ref, dep_ref})
    info.update(pod=name, replicaset=replica)
    return Finding(refs), pod


def ready_pod(raw):
    return (top_field(raw, "Status") == "Running"
            and bool(re.search(r"(?m)^[ \t]+Ready[ \t]+True[ \t]*$", raw))
            and bool(re.search(r"(?m)^[ \t]+ContainersReady[ \t]+True[ \t]*$", raw)))


def declared_ready_ports(raw):
    """Only explicit numeric port and matching TCP health-probe evidence."""
    ports = {(int(p), proto) for p, proto in re.findall(r"(?m)^[ \t]+Port:[ \t]*(\d+)/(TCP|UDP|SCTP)[ \t]*$", raw)}
    probe = {int(p) for p in re.findall(r"(?m)^[ \t]+Readiness:[ \t]+(?:grpc <pod>:|tcp-socket :)(\d+)\b", raw)}
    return ports, {(port, "TCP") for port in probe if (port, "TCP") in ports}


def service_port(raw):
    port = top_field(raw, "Port")
    target = top_field(raw, "TargetPort")
    p = re.fullmatch(r"(?:\S+\s+)?(\d+)/(TCP|UDP|SCTP)", port or "")
    t = re.fullmatch(r"(\d+)/(TCP|UDP|SCTP)", target or "")
    if not p or not t or p[2] != t[2]:
        return None
    return int(p[1]), int(t[1]), t[2]




def named_service_target(service):
    """A single observed route with a valid named destination and protocol."""
    offered = re.fullmatch(r"(?:\S+\s+)?(\d+)/(TCP|UDP|SCTP)", top_field(service, "Port") or "")
    requested = re.fullmatch(r"([a-z0-9](?:[a-z0-9-]{0,13}[a-z0-9])?)/(TCP|UDP|SCTP)",
                             top_field(service, "TargetPort") or "")
    if (not offered or not requested or not 0 < int(offered[1]) <= 65535
            or offered[2] != requested[2] or not re.search("[a-z]", requested[1])
            or "--" in requested[1]):
        return None
    return requested[1],requested[2]

def declared_named_target(ledger, service, app, pod_labels):
    """Compare a named Service target to the bound Deployment template only.

    Names resolve against container name+protocol declarations, not the
    numeric Ready probe. This does not determine effective Pod ports,
    endpoint membership, listener existence, or incident request impact.
    """
    destination = named_service_target(service)
    if destination is None:
        return "outside_scope", None
    target_name, target_protocol = destination
    manifests = [(e["step"], raw) for e,raw in observed_rows(ledger)
                 if e["tool"] == "GetAppYAML" and e["args"] == {"app_name": app}]
    if not manifests:
        return "deployment_template_unobserved", None
    ref, raw = same_read(manifests)
    spec = deployment_manifest(raw, ledger.namespace, app) if isinstance(raw, str) else None
    template = spec.get("template") if isinstance(spec, dict) else None
    meta = template.get("metadata") if isinstance(template, dict) else None
    labels = meta.get("labels") if isinstance(meta, dict) else None
    p = template.get("spec") if isinstance(template, dict) else None
    if (not isinstance(labels, dict) or not labels or not pod_labels
            or not all(isinstance(k,str) and isinstance(v,str) and pod_labels.get(k) == v
                       for k,v in labels.items()) or not isinstance(p,dict)):
        return "template_scope_unverified", None
    containers, init = p.get("containers"), p.get("initContainers", [])
    if (not isinstance(containers,list) or not containers or not isinstance(init,list)
            or not all(isinstance(c,dict) for c in containers + init)):
        return "template_inventory_unverified", None
    relevant = containers + [c for c in init if c.get("restartPolicy") == "Always"]
    names, found = set(), False
    for c in relevant:
        ports = c.get("ports", [])
        if not isinstance(ports,list):
            return "template_inventory_unverified", None
        for item in ports:
            if (not isinstance(item,dict) or type(item.get("containerPort")) is not int
                    or not 0 < item["containerPort"] <= 65535
                    or item.get("protocol","TCP") not in {"TCP","UDP","SCTP"}):
                return "template_inventory_unverified", None
            name = item.get("name", "")
            if not isinstance(name,str):
                return "template_inventory_unverified", None
            if name:
                if name in names:
                    return "template_inventory_unverified", None
                names.add(name)
            found = found or (name == target_name and item.get("protocol","TCP") == target_protocol)
    if found:
        return "template_name_and_protocol_match", ref
    # A matching name with another protocol remains a separate protocol
    # comparison. An empty named-port inventory has no contrasting binding.
    if target_name in names or not names:
        return "no_distinct_named_port_contrast", ref
    return "named_target_not_declared_by_template", ref



def endpoint_inventory_context(ledger, app, service=None):
    """Reuse a displayed endpoint value for context, never for an L finding.

    Only the availability column is requested. Keep the actual list refs,
    including their original AGE fields. Missing rows carry no information.
    """
    from cdea_backend_routes import endpoint_list
    from observation_helpers import RESOURCE_NAME
    refs, values = [], set()
    for e in ledger.entries:
        a = e["args"]
        if (e["tool"] != "GetResources" or a.get("namespace") != ledger.namespace
                or a.get("resource_type") not in {"endpoint", "endpoints", "ep"}
                or a.get("name")):
            continue
        if (e["status"] != "observed" or e.get("error") or not e["step"]
                or set(a) - {"namespace", "resource_type", "name", "label_selector", "output_wide", "show_labels"}
                or any(a.get(k) for k in ("label_selector", "output_wide", "show_labels"))):
            return None
        raw = ledger.raw(e["step"])
        lines = raw.strip().splitlines() if isinstance(raw, str) else []
        if not lines or lines[0].split() != ["NAME", "ENDPOINTS", "AGE"]:
            return None
        table = {}
        for line in lines[1:]:
            row = line.split()
            if (len(row) != 3 or not re.fullmatch(RESOURCE_NAME, row[0]) or row[0] in table
                    or not re.fullmatch(r"(?:[0-9]+[smhdy])+", row[2])
                    or (row[1] != "<none>" and not endpoint_list(row[1]))):
                return None
            table[row[0]] = row[1]
        if app not in table:
            return None
        refs.append(e["step"])
        values.add(table[app])
    if len(values) != 1:
        return None
    value, = values
    # A different, complete address set on the Service calls for a fresh
    # check. An IP without a port is not a resolved endpoint address.
    displayed = top_field(service, "Endpoints") if service is not None else None
    if ((displayed == "<none>" and value != "<none>") or
            (endpoint_list(displayed) and set(endpoint_list(displayed)) != set(endpoint_list(value)))):
        return None
    return dict(state="inventory_context", inventory_refs=refs,
                displayed_value="empty" if value == "<none>" else "populated")


def recorded_endpoints_table(ledger, app):
    """Read back one exact scoped Endpoints table; never infer cache misses."""
    exact = {"namespace": ledger.namespace, "resource_type": "endpoints", "name": app}
    def scope(e):
        a = e["args"]
        return (e["tool"] == "GetResources" and a.get("namespace") == ledger.namespace
                and a.get("resource_type") in {"endpoint", "endpoints", "ep"} and a.get("name") == app
                and not any(a.get(k) for k in ("show_labels", "output_wide", "output_yaml", "label_selector")))
    attempted = any(scope(e) for e in ledger.entries)
    ref, raw = same_read([(e["step"],raw) for e,raw in observed_rows(ledger) if scope(e)])
    if isinstance(raw, str):
        lines = raw.strip().splitlines()
        if len(lines) == 2 and lines[0].split() == ["NAME", "ENDPOINTS", "AGE"]:
            fields = lines[1].split()
            if len(fields) == 3 and fields[0] == app and re.fullmatch(r"(?:\d+[smhdy])+", fields[2]):
                return ("explicit_empty" if fields[1] == "<none>" else "not_explicitly_empty"), ref, exact
    return ("unverified" if attempted else "unread"), None, exact



def scoped_named_service_anchor(raw, namespace, app):
    """A Service's explicit same-app selector names a safe template lookup.

    This binds the request scope, not ownership, readiness, or a finding.
    """
    if not isinstance(app,str) or not app or not named(raw,namespace,app):
        return False
    if top_field(raw,"Type") not in {"ClusterIP","NodePort","LoadBalancer"} or not named_service_target(raw):
        return False
    selector=label_map(top_field(raw,"Selector") or "")
    return bool(selector and selector.get("app")==app)

def service_conditions(ledger, proposal):
    cause, target = proposal["root_cause"], proposal["fault_object"]
    ident = f"{cause}@{target}"
    b = m = l = x = Finding()
    info = {"validator": "snapshot_service", "link_scope": "captured_local_route_configuration",
            "coverage": "unverified", "next_checks": [],
            "coverage_limits": ["request_failure_not_independently_bound", "connectivity_cache_miss_ambiguous",
                                "backend_listeners_not_exhaustively_observed"]}
    def finish():
        return Candidate(ident, "snapshot", b, m, l, x), info

    if not target.startswith("app/") or not target[4:]:
        return finish()
    app = target[4:]
    rows = observed_rows(ledger)
    ns = ledger.namespace
    services = [ (e["step"], raw) for e, raw in rows
                if e["tool"] == "DescribeResource" and e["args"].get("resource_type") in {"service", "services", "svc"}
                and e["args"].get("namespace") == ns and e["args"].get("name") == app]
    service_ref, service = same_service_route_read(services, ns, app)
    if len(services) > 1 and service is None:
        b = Finding(source_conflicts=frozenset(ref for ref, _ in services))
        return finish()
    # Bind the backend first. This makes the missing Service read an
    # evidence-anchored check rather than a guess from the draft.
    names = app_pods(ledger, app, state="Running")
    if len(names) != 1:
        info["reason"] = "single_running_backend_not_bound"
        if not names:
            discover_pod_checks(ledger, app, info,
                                additional_read_anchors=service_inventory_refs(ledger,app))
            # A named Service can expose a useful next comparison before
            # the Pod/owner chain is visible. Fetch exactly its explicit app
            # template as context; no B/M/L credit from the offer or alone.
            if (cause == PORT and service_ref is not None and service is not None
                    and scoped_named_service_anchor(service,ns,app)
                    and not any(e["tool"]=="GetAppYAML" and e["args"].get("app_name")==app
                                for e in ledger.entries)):
                info["named_route_template_prerequisite"]=[check("GetAppYAML",{"app_name":app},service_ref,
                    "The same-app template might distinguish a declared named destination from a name mismatch.",
                    "An unrelated, unavailable or inconclusive template leaves the route unbound.")]
        return finish()
    backend, pod = bound_pod(ledger, app, names[0], rows, info)
    if not backend.positive:
        b = backend
        return finish()
    if not services:
        for e, raw in rows:
            if e["step"] in backend.positive and named(raw, ns, app):
                info["next_checks"] = [check("DescribeResource",
                    {"resource_type": "services", "name": app, "namespace": ns}, e["step"],
                    "The same-name Service has a route configuration inconsistent with the bound backend.",
                    "The Service observation does not establish the proposed route mismatch.")]
                info["next_check_obligations"] = ["B","M","L"]
                break
        return finish()
    if not service or not named(service, ns, app):
        return finish()
    refs = backend.positive | {service_ref}
    b = Finding(refs)
    if not ready_pod(pod):
        info["reason"] = "backend_readiness_unverified"
        return finish()
    selector = label_map(top_field(service, "Selector") or "")
    pod_labels = next((p["labels"] for _, p in ledger.facts("pod") if p["name"] == names[0]), None)
    endpoints = top_field(service, "Endpoints")
    if not selector or not pod_labels or endpoints is None:
        return finish()
    matched = all(pod_labels.get(k) == v for k, v in selector.items())
    info["selector_matches_backend"] = matched
    if cause == SELECTOR and matched:
        info["capture_counterwitness"] = {
            "kind": "service_selector_matches_bound_backend",
            "refs": sorted(refs),
            "limit": "bound_backend_only_not_request_bound"}
    info["endpoint_field"] = "empty" if endpoints in ("", "<none>") else "populated"
    mechanisms, linked = set(), set()
    if not matched:
        mechanisms.add(SELECTOR)
        # A captured empty endpoint list and a healthy intended backend
        # excluded by its labels establish a local selector impact.
        if endpoints in ("", "<none>"):
            linked.add(SELECTOR)
    mapping = service_port(service)
    if cause == SELECTOR and SELECTOR in linked and mapping:
        # The same three captured route predicates used for protocol
        # discrimination are available even with no selected endpoint.
        # Do not infer listener absence or actual request failure.
        _, dst, protocol = mapping
        ports, probe = declared_ready_ports(pod)
        if len(ports) == len(probe) == 1 and (dst, protocol) in probe:
            info["bounded_discrimination"] = {
                "domain": "bound_service_backend_declared_route_predicates",
                "coverage_refs": sorted(refs),
                "rival_counterwitnesses": {
                    PORT: {"predicate": "numeric_target_equals_declared_ready_probe_port",
                           "refs": sorted(refs)},
                    PROTOCOL: {"predicate": "route_protocol_equals_declared_ready_probe_protocol",
                               "refs": sorted(refs)}},
                "limits": ["single_bound_backend_only", "declared_probe_port_not_listener_inventory",
                           "captured_configuration_not_request_failure_or_history"]}
    if mapping and matched:
        exposed, dst, protocol = mapping
        ip = top_field(pod, "IP")
        ports, probe = declared_ready_ports(pod)
        endpoint = f"{ip}:{dst}" if ip else None
        if endpoint and endpoints == endpoint and len(probe) == 1 and len(ports) == 1:
            backend_port, backend_proto = next(iter(probe))
            info.update(service_port=exposed, target_port=dst, target_protocol=protocol,
                        ready_probe_port=backend_port, ready_probe_protocol=backend_proto)
            if dst == backend_port and cause == PORT:
                info["capture_counterwitness"] = {
                    "kind": "service_numeric_target_matches_ready_probe_port",
                    "refs": sorted(refs), "limit": "bound_backend_only_not_request_bound"}
            if dst != backend_port:
                mechanisms.add(PORT)
            if protocol != backend_proto:
                mechanisms.add(PROTOCOL)
            # A port not declared/probed is not proof that no listener exists.
            # A TCP-ready Pod behind a UDP-only route establishes protocol
            # misalignment, not a measured failed request.
            if protocol != backend_proto and dst == backend_port:
                linked.add(PROTOCOL)
                if cause == PROTOCOL:
                    # Positive discrimination within a narrowly defined
                    # captured configuration comparison, not listener or
                    # request-path exclusion. Both other predicates have
                    # explicit counterwitnesses on the same bound backend.
                    info["bounded_discrimination"] = {
                        "domain": "bound_service_backend_declared_route_predicates",
                        "coverage_refs": sorted(refs),
                        "rival_counterwitnesses": {
                            SELECTOR: {"predicate": "selector_matches_bound_ready_backend",
                                       "refs": sorted(refs)},
                            PORT: {"predicate": "numeric_target_equals_declared_ready_probe_port",
                                   "refs": sorted(refs)}},
                        "limits": ["single_bound_backend_only", "declared_probe_port_not_listener_inventory",
                                   "captured_configuration_not_request_failure_or_history"]}
            if dst != backend_port:
                info["link_limit"] = "alternative_target_listener_not_independently_excluded"
    if cause == PORT and matched:
        named_status, template_ref = declared_named_target(ledger,service,app,pod_labels)
        if named_status != "outside_scope":
            info["named_target_status"] = named_status
        if named_status == "deployment_template_unobserved" and not any(
            e["tool"] == "GetAppYAML" and e["args"].get("app_name") == app for e in ledger.entries
        ):
            info["next_checks"] = [check("GetAppYAML", {"app_name": app}, service_ref,
                "The bound workload template lacks the named Service port.",
                "The template declares the named destination, or does not resolve the claim.")]
            info["next_check_obligations"] = ["M"]
        if named_status == "named_target_not_declared_by_template":
            m = Finding(refs | {template_ref})
            info["link_limit"] = "named_target_observed_only_at_template_scope"
            endpoint_state, endpoint_ref, endpoint_args = recorded_endpoints_table(ledger,app)
            info["named_route_endpoint_capture"] = {"state": endpoint_state,
                "endpoint_ref": endpoint_ref, "scope": "snapshot_route_availability_not_incident_causation"}
            context = endpoint_inventory_context(ledger, app, service) if endpoint_state == "unread" else None
            if context:
                info["named_route_endpoint_capture"].update(context)
            elif endpoint_state == "unread":
                info["next_checks"] = [check("GetResources", endpoint_args, service_ref,
                    "A scoped Endpoints table shows the route has no captured addresses.",
                    "A captured endpoint address or unavailable return leaves linkage unestablished.")]
                # All outcomes update the captured route context only. None
                # verifies whether a named port caused the incident failure.
                info["read_goal_kind"] = "context_only"
                info["next_check_obligations"] = ["L"]
    if cause in mechanisms:
        m = Finding(refs)
    if cause in linked:
        l = Finding(refs)
    rivals = {k: Finding(refs) for k in linked - {cause}}
    x = exclusion(SERVICE_CAUSES - {cause}, rivals)
    info.update(local_mechanisms=sorted(mechanisms), locally_linked_mechanisms=sorted(linked))
    return finish()


def image_failure(raw):
    """One captured non-ready container, its image, and matching pull errors."""
    if top_field(raw, "Status") != "Pending":
        return set(), "pod_not_pending"
    # One explicit container only; multiple waiting containers require
    # separate identity and current-failure binding.
    images = re.findall(r"(?m)^[ \t]+Image:[ \t]*(\S+)[ \t]*$", raw)
    states = re.findall(r"(?m)^[ \t]+State:[ \t]*(\S+)[ \t]*$", raw)
    reasons = re.findall(r"(?m)^[ \t]+Reason:[ \t]*(\S+)[ \t]*$", raw)
    if (len(images) != 1 or states != ["Waiting"] or len(reasons) != 1
            or reasons[0] not in {"ErrImagePull", "ImagePullBackOff"}
            or not re.search(r"(?m)^[ \t]+Ready:[ \t]*False[ \t]*$", raw)):
        return set(), "single_waiting_image_not_bound"
    image = images[0]
    host = image.split("/", 1)[0]
    matches = set()
    unknown = False
    for line in raw.splitlines():
        if not re.match(r"\s*Warning\s+Failed\s+", line) or 'Failed to pull image "' not in line:
            continue
        error = re.search(r'Failed to pull image "([^"]+)": (.+)', line)
        if not error or error[1] != image:
            unknown = True
            continue
        message = error[2]
        if re.search(r"\blookup " + re.escape(host) + r"\b.*\bno such host\b", message, re.I):
            matches.add(DNS)
        elif re.search(r"\bfailed to resolve reference\b", message, re.I) and re.search(
                re.escape(image) + r": not found\s*$", message, re.I):
            matches.add(IMAGE)
        else:
            unknown = True
    return matches, "unclassified_or_ambiguous_pull_error" if unknown or len(matches) != 1 else None


def secret_context(ledger, app, pod, binding, info):
    """Bind named retrieval warnings to the active template, not absence.

    A failed cache lookup or an empty inventory is not proof of a missing
    Secret. No credential contents are requested, parsed, or stored here.
    """
    warnings = set()
    for line in pod.splitlines():
        match = re.match(r"\s*Warning\s+FailedToRetrieveImagePullSecret\s+.*Unable to retrieve some image pull secrets \(([^)]+)\)", line)
        if match:
            warnings.update(name.strip() for name in match[1].split(",")
                            if re.fullmatch(r"[a-z0-9](?:[-a-z0-9.]*[a-z0-9])?", name.strip()))
    result = {"warning_names": sorted(warnings), "template_warning_match": False,
              "absence": "unverified", "current_present_refs": []}
    if not warnings:
        return result
    rows = observed_rows(ledger)
    ns = ledger.namespace
    manifests = [(e["step"], raw) for e, raw in rows if e["tool"] == "GetAppYAML"
                 and e["args"].get("app_name") == app]
    ref, manifest = same_read(manifests)
    if not manifests:
        # Use the actual deployment observation as the check anchor.
        for e, raw in rows:
            if e["step"] in binding.positive and e["tool"] == "DescribeResource" and named(raw, ns, app):
                info["next_checks"] = [check("GetAppYAML", {"app_name": app}, e["step"],
                    "The active template references the named image pull secret.",
                    "The active template does not establish this secret reference.")]
                # CDEA annotation only: template context is a prerequisite,
                # not a direct test of credential failure, linkage or absence.
                info["next_checks"][0]["cdea_read_capability"] = {
                    "kind": "prerequisite_context", "axes": ["M"],
                    "predicate": "active_template_credential_reference"}
                info["next_check_obligations"] = ["M"]
                break
        return result
    if not manifest:
        result["source_conflicts"] = sorted(ref for ref, _ in manifests)
        return result
    spec = deployment_manifest(manifest, ns, app)
    template = (spec or {}).get("template")
    spec = template.get("spec") if isinstance(template, dict) else None
    if not isinstance(spec, dict):
        return result
    entries = spec.get("imagePullSecrets", [])
    if not isinstance(entries, list) or not all(isinstance(row, dict) and isinstance(row.get("name"), str) for row in entries):
        return result
    matches = warnings & {row["name"] for row in entries}
    images = re.findall(r"(?m)^[ \t]+Image:[ \t]*(\S+)[ \t]*$", pod)
    containers = spec.get("containers")
    if (not isinstance(containers, list) or len(containers) != 1 or not isinstance(containers[0], dict)
            or images != [containers[0].get("image")]):
        return result
    result.update(template_ref=ref, matched_names=sorted(matches), template_warning_match=bool(matches),
                  single_referenced_secret=(len(entries)==1 and len(warnings)==1 and len(matches)==1))
    inventory_attempts = [e for e in ledger.entries if e["tool"]=="GetResources"
        and e["args"].get("namespace")==ns and e["args"].get("resource_type") in {"secret","secrets"}
        and not e["args"].get("name") and not e["args"].get("label_selector")]
    result["inventory_attempt_count"] = len(inventory_attempts)
    result["inventory_observed_count"] = sum(e["status"]=="observed" for e in inventory_attempts)
    # A positive, namespace-bound observation is useful context, but cannot
    # refute a historical retrieval failure. Never read Secret data fields.
    for e, raw in rows:
        args = e["args"]
        if (e["tool"] == "GetResources" and args.get("namespace") == ns
                and args.get("resource_type") in {"secret", "secrets"}
                and not args.get("name") and not args.get("label_selector")):
            lines = [line.split() for line in raw.splitlines() if line.strip()]
            if lines and lines[0][:3] == ["NAME", "TYPE", "DATA"] and any(
                    line[0] in matches for line in lines[1:] if line):
                result["current_present_refs"].append(e["step"])
    result["inventory_status"] = ("matching_name_observed" if result["current_present_refs"] else
        "observed_without_verified_presence" if result["inventory_observed_count"] else
        "attempted_no_observed_return" if inventory_attempts else "not_requested")
    return result


def captured_credential_failure(pod, context):
    """Local credential availability, not object absence or registry validity.

    Require a single effective template reference matched by the named
    retrieval warning, a waiting container, and exclusively same-image
    anonymous authorization failures on the configured registry. Mixed or
    unclassified pull failures cannot establish this narrower causal path.
    """
    if (not context.get("single_referenced_secret") or not context.get("template_warning_match")
            or context.get("current_present_refs") or context.get("source_conflicts")):
        return False
    mechanisms, limit = image_failure(pod)
    if mechanisms or limit != "unclassified_or_ambiguous_pull_error":
        return False
    images = re.findall(r"(?m)^[ \t]+Image:[ \t]*(\S+)[ \t]*$", pod)
    if len(images)!=1 or "/" not in images[0]:
        return False
    image = images[0]
    registry = image.split("/",1)[0].lower()
    if not ("." in registry or ":" in registry or registry=="localhost"):
        return False
    errors = []
    for line in pod.splitlines():
        if not re.match(r"\s*Warning\s+Failed\s+",line) or 'Failed to pull image "' not in line:
            continue
        match = re.search(r'Failed to pull image "([^"]+)": (.+)',line)
        if not match or match[1]!=image:
            return False
        authorization = re.search(
            r"\bfailed to authorize:\s*failed to fetch anonymous token:\s*unexpected status from GET request to (https?://\S+): 401 Unauthorized\s*$",
            match[2],re.I)
        if not authorization:
            return False
        try:
            url = urlsplit(authorization[1])
            if url.scheme!="https" or url.netloc.lower()!=registry or url.username or url.password:
                return False
        except ValueError:
            return False
        errors.append(True)
    return bool(errors)


def startup_conditions(ledger, proposal, *, observable=False):
    cause, target = proposal["root_cause"], proposal["fault_object"]
    ident = f"{cause}@{target}"
    b = m = l = x = Finding()
    info = {"validator": "snapshot_startup", "link_scope": "captured_container_waiting",
            "coverage": "unverified", "next_checks": [],
            "coverage_limits": ["registry_attempt_history_not_complete",
                                "missing_secret_not_proven_by_auth_failure"]}
    def finish():
        return Candidate(ident, "snapshot", b, m, l, x), info
    if not target.startswith("app/") or not target[4:]:
        return finish()
    app = target[4:]
    names = app_pods(ledger, app, state="Pending")
    if len(names) != 1:
        if not names:
            discover_pod_checks(ledger, app, info)
        return finish()
    b, pod = bound_pod(ledger, app, names[0], observed_rows(ledger), info)
    if not b.positive:
        return finish()
    mechanisms, limit = image_failure(pod)
    refs = b.positive
    info["local_mechanisms"] = sorted(mechanisms)
    # Error classification is a distinction between displayed failure
    # messages, not an independent negative observation about a registry.
    if not limit:
        info["displayed_failure_class"] = {
            "class": next(iter(mechanisms)), "refs": sorted(refs),
            "scope": "matched_waiting_image_error_messages_only",
            "limit": "not_negative_evidence_for_other_attempts_or_secret_absence"}
    if cause in mechanisms:
        m = Finding(refs)
        if not limit:
            l = Finding(refs)
    if limit:
        info["link_limit"] = limit
    # An explicit inability to retrieve a secret is not proof the object
    # is absent; native NotFound may also be a missing cache entry.
    if re.search(r"(?m)^\s*Warning\s+FailedToRetrieveImagePullSecret\b", pod):
        info["secret_retrieval_warning"] = True
        if cause == PULL_SECRET:
            # A directly observed retrieval warning is a material indication,
            # not verified absence or a positive M/L verdict.
            info["material_observation"] = True
            info["secret_context"] = secret_context(ledger, app, pod, b, info)
            info["link_limit"] = "secret_absence_not_independently_verified"
            if info["secret_context"].get("source_conflicts"):
                m = Finding(source_conflicts=frozenset(info["secret_context"]["source_conflicts"]))
            elif observable and captured_credential_failure(pod,info["secret_context"]):
                template_ref=info["secret_context"].get("template_ref")
                if type(template_ref) is int and template_ref!=0:
                    effective_refs=frozenset(refs)|{template_ref}
                    m=l=Finding(effective_refs)
                    info["effective_credential_failure"]={
                        "refs":sorted(effective_refs),
                        "scope":"captured_unavailable_referenced_credential_and_anonymous_pull_failure",
                        "limits":["secret_object_absence_unverified","not_complete_registry_or_attempt_history"]}
                    info["link_limit"]="credential_unavailable_local_effect_not_object_absence"
                    info["next_checks"]=[]
    rivals = {k: Finding(refs) for k in mechanisms - {cause}} if not limit else {}
    x = exclusion(STARTUP_CAUSES - {cause}, rivals)
    return finish()
