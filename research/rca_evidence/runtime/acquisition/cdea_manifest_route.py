"""Optional discovery from an observed Service / Deployment discrepancy.

A template is only a reason to inspect the route. Every live read is
replanned, and only the independent validators assign B, M, L or X.
"""
from dataclasses import replace
import re
import yaml

from asrs_scheduling import observed_rows
from asrs_workload import SERVICE_CAUSES, named_service_target, service_port, top_field, ready_pod
from cdea_actions import Check, select_check
from cdea_route_inventory import direct_route_refs
from cdea_selector_context import _labels
from observation_helpers import inventory, resource_type, RESOURCE_NAME

ROLE = "manifest_route_discovery"


class _UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep=deep)
        if len(result) != len(node.value):
            raise ValueError("duplicate mapping keys")
        return result


def discrepancy(raw, namespace, name):
    """One unambiguous pair and one port. No listener or traffic inference."""
    if not isinstance(raw, str):
        return None
    try:
        docs = [x for x in yaml.load_all(raw, Loader=_UniqueLoader) if isinstance(x, dict)]
        dep, = [x for x in docs if x.get("kind") == "Deployment"]
        svc, = [x for x in docs if x.get("kind") == "Service"]
        for doc in (dep, svc):
            if (doc["metadata"]["namespace"], doc["metadata"]["name"]) != (namespace, name):
                return None
        template = dep["spec"]["template"]
        labels = template["metadata"]["labels"]
        route = svc["spec"]
        selector = route["selector"]
        if route.get("type", "ClusterIP") not in {"ClusterIP", "NodePort", "LoadBalancer"}:
            return None
        if any(not isinstance(d, dict) or not d or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in d.items())
                for d in (selector, labels)):
            return None
        source, = route["ports"]
        exposed = source["port"]
        target = source.get("targetPort", exposed)
        protocol = source.get("protocol", "TCP")
        if (type(exposed) is not int or not 0 < exposed <= 65535
                or protocol not in {"TCP", "UDP", "SCTP"}
                or not ((type(target) is int and 0 < target <= 65535)
                        or (isinstance(target, str) and re.fullmatch(r"[a-z0-9][-a-z0-9]{0,14}", target)))):
            return None
        if selector.items() <= labels.items():
            if template["spec"].get("initContainers"):
                return None
            container, = template["spec"]["containers"]
            port, = container["ports"]
            declared = port["containerPort"]
            proto = port.get("protocol", "TCP")
            if (type(declared) is not int or not 0 < declared <= 65535
                    or proto not in {"TCP", "UDP", "SCTP"}):
                return None
            if isinstance(target, str):
                declared = port.get("name")
                if not isinstance(declared, str) or not declared:
                    return None
            if (target, protocol) == (declared, proto):
                return None
        return selector, exposed, target, protocol
    except (yaml.YAMLError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def blocked(ledger):
    state = getattr(ledger, "state", {})
    return state.get("conflicts") or state.get("conflicting_pods") or any(
        "conflict" in v.values() for v in state.get("V", {}).values())


def _manifest(ledger, name):
    matches = [e for e in ledger.entries if e["tool"] == "GetAppYAML"
               and e["args"].get("app_name") == name]
    if len(matches) != 1:
        return None
    entry, = matches
    if (entry["step"] <= 0 or entry["status"] != "observed" or entry.get("error")
            or entry["args"] != {"app_name": name}
            or entry.get("facts", {}).get("manifest", {}).get("name") != name):
        return None
    return entry["step"]


SERVICE_KINDS = {"service", "services", "svc"}
ENDPOINT_KINDS = {"endpoint", "endpoints", "ep"}


def _route_reads(ledger, kinds):
    return [e for e in ledger.entries if e["tool"] == "GetResources"
            and resource_type(e["args"]) in kinds
            and e["args"].get("namespace") == ledger.namespace]


def _empty_endpoint_anchor(ledger, name):
    """Nominate a detail read only. Never use an endpoint as Service identity."""
    from asrs_workload import endpoint_inventory_context
    rows = _route_reads(ledger, ENDPOINT_KINDS)
    if len(rows) != 1 or rows[0]["step"] <= 0:
        return None
    context = endpoint_inventory_context(ledger, name)
    if context and context["displayed_value"] == "empty":
        return rows[0]["step"]
    return None


def discovery(ledger, registry):
    """Only a fresh member of the three required observations can open this path."""
    entries = ledger.entries
    if not entries or not hasattr(ledger, "state"):
        return None
    last = entries[-1]
    ns = ledger.namespace
    if last["tool"] == "GetAppYAML" and last["step"] < 0:
        return _aligned_named_plan(ledger, registry)
    if (last["step"] <= 0 or last["status"] != "observed" or last.get("error")
            or last["tool"] not in {"GetAppYAML", "GetResources"}
            or blocked(ledger) or ledger.state.get("H")):
        return None

    def tables(kinds):
        return [e for e in entries if e["tool"] == "GetResources"
                and resource_type(e["args"]) in kinds and e["args"].get("namespace") == ns
                and not e["args"].get("label_selector") and not e["args"].get("name")]

    services = tables(SERVICE_KINDS)
    # Never bypass an existing Service inventory that is ambiguous,
    # filtered, missing the target, or inconsistent with the manifest.
    fallback = not _route_reads(ledger, SERVICE_KINDS)
    if fallback:
        services = tables(ENDPOINT_KINDS)
    pods = tables({"pods"})
    if (len(services) != 1 or len(pods) != 1 or pods[0]["status"] != "observed"
            or pods[0].get("error") or not inventory(ledger.raw(pods[0]["step"]))):
        return None
    anchor_ref, pod_ref = services[0]["step"], pods[0]["step"]
    if last["tool"] == "GetAppYAML":
        names = [last["args"].get("app_name")]
    elif last["step"] in (anchor_ref, pod_ref):
        names = [m["name"] for ref, m in ledger.facts("manifest") if ref > 0]
    else:
        return None
    rows = observed_rows(ledger)
    options = []
    for name in names:
        if not isinstance(name, str) or not re.fullmatch(RESOURCE_NAME, name):
            continue
        ref = _manifest(ledger, name)
        anchored = (_empty_endpoint_anchor(ledger, name) == anchor_ref if fallback
                    else anchor_ref in direct_route_refs(ledger, name, rows))
        if (ref is None or not anchored
                or any(e["tool"] == "DescribeResource" and e["args"].get("namespace") == ns
                       and e["args"].get("name") == name
                       and resource_type(e["args"]) in {"service", "svc", "services", "deployments"}
                       for e in entries)
                or not discrepancy(ledger.raw(ref), ns, name)):
            continue
        options.append((name, ref))
    if len(options) != 1:
        return None
    name, manifest_ref = options[0]
    offer = dict(tool="DescribeResource", arguments=dict(resource_type="services", namespace=ns, name=name),
                 basis=anchor_ref, supports="The captured Service repeats the displayed route discrepancy.",
                 challenges="The actual Service may differ from the manifest.")
    wire, _ = select_check([offer], ledger, registry)
    if not wire:
        return None
    refs = sorted([manifest_ref, anchor_ref, pod_ref])
    check = Check(ROLE, wire["tool"], wire["arguments"], evidence_refs=tuple(refs))
    group = frozenset({check.signature})
    return ("Check the displayed Service route against the observed template.",
            [replace(check, read_groups=((group, group),))], refs)


def _current(ledger, result):
    receipt = (result or {}).get("receipt")
    return (receipt and ledger.entries and receipt == ledger.entries[-1] and receipt["step"] < 0
            and receipt["status"] == "observed" and not receipt.get("error") and not blocked(ledger))


def _matches(raw, ns, name, expected):
    if (not expected or top_field(raw, "Name") != name or top_field(raw, "Namespace") != ns
            or top_field(raw, "Type") not in {"ClusterIP", "NodePort", "LoadBalancer"}
            or top_field(raw, "Endpoints") is None):
        return False
    selector, exposed, target, proto = expected
    if _labels(top_field(raw, "Selector") or "") != selector:
        return False
    if type(target) is int:
        if service_port(raw) != (exposed, target, proto):
            return False
    elif (named_service_target(raw) != (target, proto)
          or (top_field(raw, "Port") or "").split()[-1:] != [f"{exposed}/{proto}"]):
        return False
    return True


def finish(engine, read, remaining_models):
    """The fresh Service description must confirm the template discrepancy."""
    ledger = engine.ledger
    if not _current(ledger, read):
        return
    entry = read["receipt"]
    name = entry["args"]["name"]
    manifest_ref = _manifest(ledger, name)
    if manifest_ref is None:
        return
    expected = discrepancy(ledger.raw(manifest_ref), ledger.namespace, name)
    raw = ledger.raw(entry["step"])
    if not _route_reads(ledger, SERVICE_KINDS):
        if (_empty_endpoint_anchor(ledger, name) is None
                or top_field(raw, "Endpoints") not in ("", "<none>")):
            return
    if _matches(raw, ledger.namespace, name, expected):
        _bind(engine, name, raw, remaining_models, include_deployment=True)


def finish_named(engine, deployment_read, template_read, remaining_models):
    """Reuse a fresh named Service -> Deployment -> template path exactly once."""
    ledger = engine.ledger
    if (not hasattr(ledger, "state") or len(ledger.entries) < 3 or ledger.state.get("H")
            or not _current(ledger, template_read)):
        return
    if (ledger.entries[-3]["step"] != engine.last_native_ref
            or ledger.entries[-2] != (deployment_read or {}).get("receipt")):
        return
    context = _named_context(ledger)
    if context:
        name, deployment = context
        _bind(engine, name, deployment, remaining_models, include_deployment=False)


def _named_context(ledger):
    if len(ledger.entries) < 3 or ledger.state.get("H") or blocked(ledger):
        return
    svc, dep, template = ledger.entries[-3:]
    ns = ledger.namespace
    name = svc["args"].get("name")
    if (not name or svc["step"] <= 0 or dep["step"] >= 0 or template["step"] >= 0
            or template["status"] != "observed" or template.get("error")
            or template["tool"] != "GetAppYAML" or template["args"] != {"app_name": name}
            or resource_type(svc["args"]) not in {"services", "service", "svc"}
            or resource_type(dep["args"]) != "deployments"
            or any(e["tool"] != "DescribeResource" or e["args"].get("namespace") != ns
                   or e["args"].get("name") != name or e["status"] != "observed" or e.get("error")
                   for e in (svc, dep))):
        return
    for e in ledger.entries[:-3]:
        args = e["args"]
        if (e["tool"] == "GetAppYAML" and args.get("app_name") == name
                or e["tool"] == "DescribeResource" and args.get("namespace") == ns
                and args.get("name") == name
                and resource_type(args) in {"service", "services", "svc", "deployments"}):
            return
    route = ledger.raw(svc["step"])
    deployment = ledger.raw(dep["step"])
    expected = discrepancy(ledger.raw(template["step"]), ns, name)
    if (not expected or not isinstance(expected[2], str) or not _matches(route, ns, name, expected)
            or top_field(deployment, "Name") != name or top_field(deployment, "Namespace") != ns):
        return
    return name, deployment


def _aligned_named_plan(ledger, registry):
    """Last-resort discovery only when the ordinary planner has no admitted read."""
    from cdea_pod_views import aligned_pod

    context = _named_context(ledger)
    if not context:
        return None
    _, deployment = context
    active = (top_field(deployment, "NewReplicaSet") or "").split()
    if not active:
        return None
    match = aligned_pod(ledger, active[0])
    if not match:
        return None
    pod, inventory_refs = match
    offer = dict(tool="DescribeResource",
                 arguments=dict(resource_type="pods", namespace=ledger.namespace, name=pod),
                 basis=inventory_refs[-1],
                 supports="The Pod description can identify its owner and readiness.",
                 challenges="The owner or current state may disagree with the proposed route.")
    wire, _ = select_check([offer], ledger, registry)
    if not wire:
        return None
    refs = sorted(set(inventory_refs) | {e["step"] for e in ledger.entries[-3:]})
    check = Check("service_workload_discovery", wire["tool"], wire["arguments"], evidence_refs=tuple(refs))
    group = frozenset({check.signature})
    return ("Verify the unique Pod shared by the scoped inventory views.",
            [replace(check, read_groups=((group, group),))], refs)


def _bind(engine, name, raw, remaining_models, *, include_deployment):
    ledger = engine.ledger
    ns = ledger.namespace
    # No extra inventory calls. Re-admit just the ownership path from the
    # current planner and the previous actual response, one edge at a time.
    replica = None
    stages = ("deployments", "pods", "replicasets") if include_deployment else ("pods", "replicasets")
    for kind in stages:
        plan, _ = engine._plan()
        if not plan or len(plan[1]) != 1 or (kind != "replicasets" and ledger.state["H"]):
            return
        check, = plan[1]
        args = check.arguments
        if (check.tool != "DescribeResource" or resource_type(args) != kind
                or args.get("namespace") != ns or not args.get("name")):
            return
        if kind == "deployments":
            if check.role != "service_workload_discovery" or args["name"] != name:
                return
        elif kind == "pods":
            active = (top_field(raw, "NewReplicaSet") or "").split()
            if (check.role != "service_workload_discovery" or not active
                    or not args["name"].startswith(active[0] + "-")):
                return
            replica = active[0]
        else:
            targets = {h for _, _, h, axis in check.candidate_groups if axis == "B"}
            if (args["name"] != replica or check.role != "validator_read"
                    or ledger.entries[-1]["step"] not in check.evidence_refs
                    or any(axis != "B" or not h.endswith("@app/" + name)
                           for _, _, h, axis in check.candidate_groups)
                    or not targets.intersection(c + "@app/" + name for c in SERVICE_CAUSES)
                    or top_field(raw, "Controlled By") != "ReplicaSet/" + replica or not ready_pod(raw)):
                return
        record = dict(source_step=engine.last_native_ref, trigger="manifest_route_binding",
                      prerequisite_receipt=ledger.entries[-1]["step"], status="no_admitted_read", read=None)
        engine.records.append(record)
        follow = engine._acquire(record, remaining_models, recovery=False, bound_plan=(plan[0], (check,)))
        if not _current(ledger, follow) or follow["receipt"]["args"] != args:
            return
        raw = ledger.raw(follow["receipt"]["step"])
        if top_field(raw, "Name") != args["name"] or top_field(raw, "Namespace") != ns:
            return
