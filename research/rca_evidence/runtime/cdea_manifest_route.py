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


def discovery(ledger, registry):
    entries = ledger.entries
    if not entries or entries[-1]["tool"] != "GetAppYAML" or not hasattr(ledger, "state"):
        return None
    last = entries[-1]
    ns = ledger.namespace
    name = last.get("facts", {}).get("manifest", {}).get("name")
    if (last["step"] <= 0 or last["status"] != "observed" or last.get("error")
            or not isinstance(name, str) or not re.fullmatch(RESOURCE_NAME, name)
            or last["args"] != {"app_name": name} or blocked(ledger) or ledger.state.get("H")):
        return None
    for e in entries[:-1]:
        a = e["args"]
        if e["tool"] == "GetAppYAML" and a.get("app_name") == name:
            return None
        if (e["tool"] == "DescribeResource" and a.get("namespace") == ns
                and a.get("name") == name and resource_type(a) in {"service", "svc", "services", "deployments"}):
            return None
    # A repeated, filtered or inconsistent inventory cannot nominate a new route.
    def tables(kinds):
        return [e["step"] for e in entries if e["tool"] == "GetResources"
                and resource_type(e["args"]) in kinds and e["args"].get("namespace") == ns
                and not e["args"].get("label_selector") and not e["args"].get("name")]
    services = tables({"service", "svc", "services"})
    pods = tables({"pods"})
    if (len(services) != 1 or len(pods) != 1
            or services[0] not in direct_route_refs(ledger, name, observed_rows(ledger))
            or not any(e["step"] == pods[0] and e["status"] == "observed" and not e.get("error")
                       for e in entries)
            or not inventory(ledger.raw(pods[0])) or not discrepancy(ledger.raw(last["step"]), ns, name)):
        return None
    offer = dict(tool="DescribeResource", arguments=dict(resource_type="services", namespace=ns, name=name),
                 basis=services[0], supports="The captured Service repeats the displayed route discrepancy.",
                 challenges="The actual Service may differ from the manifest.")
    wire, _ = select_check([offer], ledger, registry)
    if not wire:
        return None
    refs = sorted([last["step"], services[0], pods[0]])
    check = Check(ROLE, wire["tool"], wire["arguments"], evidence_refs=tuple(refs))
    group = frozenset({check.signature})
    return ("Check the displayed Service route against the observed template.",
            [replace(check, read_groups=((group, group),))], refs)


def finish(engine, read, remaining_models):
    """Stop on disagreement, another scope, another choice or a missing receipt."""
    ledger = engine.ledger
    ns = ledger.namespace
    def current(result):
        receipt = (result or {}).get("receipt")
        return (receipt and receipt == ledger.entries[-1] and receipt["step"] < 0
                and receipt["status"] == "observed" and not receipt.get("error") and not blocked(ledger))
    if not current(read):
        return
    entry = read["receipt"]
    name = entry["args"]["name"]
    expected = discrepancy(ledger.raw(engine.last_native_ref), ns, name)
    raw = ledger.raw(entry["step"])
    if (not expected or top_field(raw, "Name") != name or top_field(raw, "Namespace") != ns
            or top_field(raw, "Type") not in {"ClusterIP", "NodePort", "LoadBalancer"}
            or top_field(raw, "Endpoints") is None):
        return
    selector, exposed, target, proto = expected
    if _labels(top_field(raw, "Selector") or "") != selector:
        return
    if type(target) is int:
        if service_port(raw) != (exposed, target, proto):
            return
    elif (named_service_target(raw) != (target, proto)
          or (top_field(raw, "Port") or "").split()[-1:] != [f"{exposed}/{proto}"]):
        return
    # No extra inventory calls. Re-admit just the ownership path from the
    # current planner and the previous actual response, one edge at a time.
    replica = None
    for kind in ("deployments", "pods", "replicasets"):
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
        if not current(follow) or follow["receipt"]["args"] != args:
            return
        raw = ledger.raw(follow["receipt"]["step"])
        if top_field(raw, "Name") != args["name"] or top_field(raw, "Namespace") != ns:
            return
