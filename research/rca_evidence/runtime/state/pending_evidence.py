"""Optional CDEA investigation view. No verdicts, scoring, execution or stop authority."""
from collections import defaultdict
import re

import yaml

from cdea_manifest_route import _UniqueLoader

from asrs_decision import Finding
from asrs_runtime_faults import probe_evidence
from asrs_workload import IMAGE, PULL_SECRET, captured_credential_failure, image_failure, secret_context
from asrs_component_effect import COMPONENT_SERVICES, state
from cdea_address_comparison import compare
from cdea_candidate_sets import usable_refs
from cdea_quiet_placement import PlacementLedger
from cdea_scoped_checks import ask
from incident_path_witness import directed_paths
from observation_helpers import RESOURCE_NAME, resource_type


def _service(ledger):
    """Rebuild on the entire prefix so that conflicting observations retract a lead."""
    row = compare(ledger, require_fresh=False)
    if not row or row.get("endpoint_pod_env_port", row["template_port"]) != row["template_port"]:
        return None
    source, owner = row["lookup_failed"]
    target = row["template_edge"][1]
    refs = set(row["refs"])
    topology = "unread"
    # A dependency tree can display both hops. A missing edge is not a denial.
    trees = defaultdict(set)
    for e in ledger.entries:
        args = e["args"]
        root = args.get("service_name")
        if (e["tool"] != "GetServiceDependencies" or root not in (source, owner)
                or args.get("namespace", ledger.namespace) != ledger.namespace):
            continue
        if e["status"] != "observed" or e.get("error"):
            return None
        trees[root].add(ledger.raw(e["step"]))
        refs.add(e["step"])
    if any(len(versions) != 1 for versions in trees.values()):
        return None
    if owner in trees and (owner, target) not in directed_paths(next(iter(trees[owner])), owner):
        return None
    if source in trees:
        paths = directed_paths(next(iter(trees[source])), source)
        topology = "displayed" if (source, owner, target) in paths else "unconfirmed"
    missing = ["effective_client_use", "failure_on_configured_hop"]
    if topology != "displayed":
        missing.insert(0, "two_hop_dependency")
    return dict(kind="address_difference", candidate="service_env_var_address_mismatch@app/" + owner,
                refs=sorted(refs), comparison=row, topology=topology, missing=missing)


def _components(ledger):
    """Exactly one interpretation across reads of the same (node, service)."""
    by_service = {service: cause for cause, service in COMPONENT_SERVICES.items()}
    attempts = defaultdict(list)
    for e in ledger.entries:
        args = e["args"]
        node, service = args.get("node_name"), args.get("service_name")
        if (e["tool"] == "CheckNodeServiceStatus" and isinstance(node, str)
                and re.fullmatch(RESOURCE_NAME, node) and isinstance(service, str)
                and service in by_service and args.get("namespace", ledger.namespace) == ledger.namespace):
            attempts[node, service].append(e)
    evaluated = {c.identity for c, _ in ledger.evaluated}
    for (node, service), entries in sorted(attempts.items()):
        identity = by_service[service] + "@node/" + node
        if identity in evaluated:
            continue
        if all(e["status"] == "observed" and not e.get("error")
               and state(ledger.raw(e["step"]), node, service) == "stopped" for e in entries):
            yield dict(kind="stopped_component", candidate=identity,
                       refs=sorted(e["step"] for e in entries),
                       missing=["responsibility", "replacement_coverage", "workload_effect"])


def _bindings(ledger):
    """Group shared owner prerequisites. Never equate an app label with ownership."""
    groups = defaultdict(set)
    for candidate, info in ledger.evaluated:
        if (info.get("candidate_source") != "observed" or candidate.conditions["B"] != "unknown"
                or info.get("next_check_obligations") != ["B"]
                or any(v in ("refuted", "conflict") for v in candidate.conditions.values())):
            continue
        for wire in info.get("next_checks", []):
            args = wire["arguments"]
            kind = resource_type(args)
            if (wire["tool"] != "DescribeResource" or args.get("namespace") != ledger.namespace
                    or kind not in ("replicasets", "deployments") or not args.get("name")):
                continue
            fact, owner = (("pod", "ReplicaSet") if kind == "replicasets" else ("replicasets", "Deployment"))
            ref = wire["basis"]
            obj = dict(ledger.facts(fact)).get(ref, {})
            if obj.get("owner") == owner + "/" + args["name"]:
                groups[ref, kind, args["name"]].add(candidate.identity)
    for (ref, kind, name), identities in sorted(groups.items()):
        yield dict(kind="ownership_gap", candidates=sorted(identities), refs=[ref],
                   missing=["active_owner"], prerequisite=dict(resource_type=kind, name=name))


class PendingLedger(PlacementLedger):
    """Separate CDEA-only view. H, V, Q, progress and the strict evaluator stay unchanged."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.state["pending"] = []

    def append(self, step):
        super().append(step)
        self.state["pending"] = []
        if (self.state["conflicts"] or self.state["conflicting_pods"]
                or any("conflict" in c.conditions.values() for c, _ in self.evaluated)):
            return
        valid = usable_refs(self)
        service = _service(self)
        leads = [*_components(self), *_bindings(self)]
        if service:
            leads.append(service)
        self.state["pending"] = [r for r in leads if r["refs"] and set(r["refs"]) <= valid]


def dependency_check(ledger, registry, comparison):
    """Offer one static topology test in an existing comparison, never an automatic read."""
    pending = ledger.state["pending"]
    if len(pending) != 1 or pending[0].get("comparison") != comparison or pending[0]["topology"] != "unread":
        return None
    source, _ = comparison["lookup_failed"]
    anchor = next((e["step"] for e in ledger.entries if e["step"] in comparison["refs"]
                   and e["tool"] in ("GetErrorLogs", "GetRecentLogs")
                   and e["args"].get("service_name") == source), None)
    if anchor is None:
        return None
    return ask(ledger, registry, "two_hop_dependency", "GetServiceDependencies",
               {"service_name": source}, anchor,
               "Check whether the caller tree displays both hops. Topology cannot prove a failed request.")


def _local_signal(ledger, app, pod_ref, candidates):
    """Estimate what a verified binding could unlock, without assigning any finding."""
    raw = ledger.raw(pod_ref)
    causes = {identity.partition("@")[0] for identity in candidates}
    if causes.intersection(probe_evidence(raw)["mechanisms"]):
        return True
    mechanisms, limit = image_failure(raw)
    if not limit and causes.intersection(mechanisms):
        return True
    if PULL_SECRET in causes:
        context = secret_context(ledger, app, raw, Finding(), {})
        return captured_credential_failure(raw, context)
    return False


def _matched_template(ledger, manifests, app):
    if len(manifests) != 1:
        return None
    manifest, = manifests
    selector = manifest["facts"].get("manifest", {}).get("selector")
    if (manifest["args"].get("namespace", ledger.namespace) != ledger.namespace
            or not isinstance(selector, dict) or not selector or selector.get("app") != app
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in selector.items())):
        return None
    try:
        docs = list(yaml.load_all(ledger.raw(manifest["step"]), Loader=_UniqueLoader))
    except (yaml.YAMLError, ValueError, TypeError, RecursionError):
        return None
    deployments = [d for d in docs if isinstance(d, dict) and d.get("kind") == "Deployment"]
    if (len(deployments) != 1 or not isinstance(deployments[0].get("spec"), dict)
            or deployments[0]["spec"].get("selector") != {"matchLabels": selector}):
        return None
    return selector, {manifest["step"]}, deployments[0]["spec"]


def _exact_owner(raw, ns, obj):
    # The early path needs a unique displayed owner, never a Pod-name heuristic.
    for field, expected in (("Name", obj["name"]), ("Namespace", ns), ("Controlled By", obj["owner"])):
        values = re.findall(rf"(?m)^{field}:[ \t]*([^\r\n]*)$", raw)
        if len(values) != 1 or values[0].strip() != expected:
            return False
    return bool(re.fullmatch(rf"(?:ReplicaSet|Deployment)/{RESOURCE_NAME}", obj["owner"]))


def _unambiguous_app(raw, app):
    blocks = re.findall(r"(?m)^Labels:[ \t]*([^\n]*(?:\n[ \t]+[\w./-]+=[^\n]*)*)", raw)
    return (len(blocks) == 1 and re.findall(r"(?:^|[\s,])app=([^\s,]+)", blocks[0]) == [app])


def _single_container(spec):
    """Require a single ordinary workload container."""
    template = spec.get("template")
    if not isinstance(template, dict) or not isinstance(template.get("spec"), dict):
        return None
    spec = template["spec"]
    containers = spec.get("containers")
    if (spec.get("initContainers") or not isinstance(containers, list)
            or len(containers) != 1 or not isinstance(containers[0], dict)):
        return None
    return containers[0]


def _same_image(raw, spec):
    container = _single_container(spec)
    if not container:
        return False
    images = re.findall(r"(?m)^[ \t]+Image:[ \t]*(\S+)[ \t]*$", raw)
    return images == [container.get("image")]


def _matches_probes(raw, spec):
    """Compare both probe transports and numeric ports, not request success or causality."""
    container = _single_container(spec)
    evidence = probe_evidence(raw)
    if not container or not evidence["mechanisms"]:
        return False
    for kind in ("readiness", "liveness"):
        probe = container.get(kind + "Probe")
        if not isinstance(probe, dict):
            return False
        keys = set(probe) & {"grpc", "tcpSocket", "httpGet", "exec"}
        if len(keys) != 1 or "exec" in keys:
            return False
        key, = keys
        config = probe[key]
        if (not isinstance(config, dict) or type(config.get("port")) is not int
                or config.get("host") or config.get("scheme", "HTTP") != "HTTP"):
            return False
        proto = {"grpc": "grpc", "httpGet": "http", "tcpSocket": "tcp"}[key]
        if evidence.get(kind) != [proto, config["port"]]:
            return False
    return True


def owner_check(ledger, registry, *, early=False):
    """One shared prerequisite. The optional early path requires direct Pod evidence.

    The template motivates investigation. Only the existing validator can establish B.
    """
    from cdea_workload_checks import agreement
    pending = ledger.state["pending"]
    if len(pending) != 1 or pending[0]["kind"] != "ownership_gap":
        return None
    if any(all(c.conditions[k] == "supported" for k in "BM") for c, _ in ledger.evaluated):
        return None
    group = pending[0]
    targets = {name.partition("@")[2] for name in group["candidates"]}
    if len(group["candidates"]) < 2 or len(targets) != 1:
        return None
    target, = targets
    if not target.startswith("app/"):
        return None
    app = target[4:]
    manifests = [e for e in ledger.entries if e["tool"] == "GetAppYAML"
                 and e["args"].get("app_name") == app]
    if manifests:
        match = _matched_template(ledger, manifests, app)
        if not match:
            return None
        selector, refs, spec = match
    elif early and re.fullmatch(RESOURCE_NAME, app):
        # A label only nominates the app. The normal owner chain must still verify it.
        selector, refs = {"app": app}, set()
    else:
        return None
    pods = [(ref, pod) for ref, pod in ledger.facts("pod")
            if selector.items() <= (pod.get("labels") or {}).items()]
    if len(pods) != 1:
        return None
    (pod_ref, pod), = pods
    if early and (not _exact_owner(ledger.raw(pod_ref), ledger.namespace, pod)
                  or not _unambiguous_app(ledger.raw(pod_ref), app)):
        return None
    if not _local_signal(ledger, app, pod_ref, group["candidates"]):
        return None
    basis, = group["refs"]
    needed = group["prerequisite"]
    if needed["resource_type"] == "replicasets":
        if pod_ref != basis:
            return None
    else:
        replica = dict(ledger.facts("replicasets"))[basis]
        if early and not _exact_owner(ledger.raw(basis), ledger.namespace, replica):
            return None
        if pod.get("owner") != "ReplicaSet/" + replica["name"] or needed["name"] != app:
            return None
    refs.update((basis, pod_ref))
    if ledger.entries[-1]["step"] not in refs or not refs <= usable_refs(ledger):
        return None
    goal = "shared_binding"
    if early:
        raw = ledger.raw(pod_ref)
        image_causes, limitation = image_failure(raw)
        if not limitation and image_causes == {IMAGE}:
            if not manifests:
                # The event reports the image used. Check desired state before chasing ownership.
                choice = ask(ledger, registry, "image_template", "GetAppYAML", {"app_name": app},
                             pod_ref, "Compare the failed image reference with the workload template. "
                             "A label alone cannot establish ownership.")
                return (choice[0], choice[1], sorted(refs)) if choice else None
            if not _same_image(raw, spec):
                return None
        elif probe_evidence(raw)["mechanisms"]:
            if manifests and not _matches_probes(raw, spec):
                return None
            if needed["resource_type"] == "replicasets":
                goal = "probe_template_binding" if manifests else "probe_pod_binding"
        elif not manifests:
            return None
    wire = agreement(ledger, registry, "broad")
    if (not wire or wire["basis"] != basis or resource_type(wire["arguments"]) != needed["resource_type"]
            or wire["arguments"]["name"] != needed["name"]):
        return None
    if goal == "probe_template_binding":
        wire = dict(wire, supports="Pod and template agree on both probe protocols and ports. "
                    "Check the displayed controller before attributing this configuration.")
    return goal, wire, sorted(refs)
