"""Bound node component state to independent captured node and Pod effects.

The local effect is not a request-level outage or a complete rival universe.
Only admitted, exact-identity observations can contribute. No cache-key reads,
case category, or ground truth are used by this validator.
"""
import re

from asrs_decision import Finding
from asrs_scheduling import observed_rows, check
from asrs_workload import top_field
from observation_helpers import named, RESOURCE_NAME

COMPONENT_CAUSES = {
    "containerd_unavailable": "containerd",
    "kubelet_unavailable": "kubelet",
}
NODE_COMPONENTS = frozenset(COMPONENT_CAUSES) | {
    "kube_proxy_unavailable", "kube_scheduler_unavailable"}

# Fixed mechanism catalogue, not a cache-key or case-specific inventory.
COMPONENT_SERVICES = dict(COMPONENT_CAUSES, kube_proxy_unavailable="kube-proxy",
                          kube_scheduler_unavailable="kube-scheduler")


def component_state_discrimination(ledger, node, cause, binding, mechanism, linkage, info):
    """Distinguish the two direct runtime-operation providers on this node.

    The independently witnessed kubelet heartbeat or runtime socket failure
    defines this local operation domain; scheduler/proxy state cannot establish
    that operation's failure. Unknown out-of-domain rivals remain unknown.
    Observed stopped/conflicting out-of-domain rivals still block certification.
    """
    if not all(f.verdict == "supported" for f in (binding, mechanism, linkage)):
        return
    effect = info.get("component_effect", {})
    if (effect.get("node") != node or effect.get("component") != COMPONENT_SERVICES[cause]
            or not effect.get("pod_witnesses")):
        return
    refs = binding.positive | mechanism.positive | linkage.positive
    witnesses, missing, blocked, adverse = {}, [], [], []
    for rival, service in sorted(COMPONENT_SERVICES.items()):
        if rival == cause:
            continue
        attempts = [(entry, step) for entry, step in zip(ledger.entries, ledger.steps, strict=True)
                    if entry["tool"] == "CheckNodeServiceStatus"
                    and entry["args"].get("node_name") == node
                    and entry["args"].get("service_name") == service]
        states = [state(step.observation, node, service)
                  if entry["status"] == "observed" and isinstance(step.observation, str) else None
                  for entry, step in attempts]
        if "stopped" in states:
            adverse.append(rival)
        if not attempts:
            missing.append(rival)
        elif all(value == "running" for value in states):
            witnesses[rival] = {"predicate": "same_node_component_service_active_running",
                                "refs": sorted({entry["step"] for entry, _ in attempts})}
        else:
            blocked.append(rival)
    peer, = set(COMPONENT_CAUSES) - {cause}
    info["component_discrimination"] = {
        "scope": "captured_same_node_stopped_service_predicates",
        "missing": missing, "blocked": blocked, "adverse": adverse,
        "operation_peer": peer, "running_witnesses": witnesses,
        "anchor_refs": sorted(refs)}
    if not missing and not blocked:
        domain = "captured_same_node_stopped_service_predicates"
        selected = witnesses
    elif peer in witnesses and not adverse:
        domain = "captured_runtime_operation_provider_state_predicates"
        selected = {peer: witnesses[peer]}
    else:
        return
    info["bounded_discrimination"] = {
        "domain": domain,
        "coverage_refs": sorted(refs | {ref for w in selected.values() for ref in w["refs"]}),
        "rival_counterwitnesses": selected,
        "outside_domain_causes": sorted(NODE_COMPONENTS - {cause} - set(selected)),
        "limits": ["same_node_captured_service_state_only",
                   "active_service_not_complete_functionality_or_request_path",
                   "outside_domain_causes_not_excluded",
                   "not_same_attempt_or_global_exclusion"]}


def state(raw, node, service):
    if top_field(raw, "Service") != service or top_field(raw, "Node") != node:
        return None
    values = re.findall(r"(?m)^[ \t]+Active:[ \t]+([^\r\n]+)$", raw)
    if len(values) != 1:
        return None
    if values[0].startswith(("inactive (dead)", "failed (Result:")):
        return "stopped"
    if values[0].startswith("active (running)"):
        return "running"
    return None


def node_ready(raw, component):
    values = re.findall(r"(?m)^[ \t]+Ready[ \t]+(False|Unknown|True)[ \t]+([^\r\n]+)$", raw)
    if len(values) != 1:
        return False
    status, detail = values[0]
    if component == "containerd":
        return status == "False" and bool(re.search(
            r"\bKubeletNotReady[ \t]+container runtime is down[ \t]*$", detail))
    return status == "Unknown" and bool(re.search(
        r"\bNodeStatusUnknown[ \t]+Kubelet stopped posting node status\.[ \t]*$", detail))


def listed_pods(raw, namespace):
    # A named row is an identity anchor, not proof of inventory completeness.
    block = re.search(r"(?ms)^Non-terminated Pods:[^\r\n]*\r?\n(.*?)(?=^[^ \t\r\n]|\Z)", raw)
    if not block:
        return []
    lines = block[1].splitlines()
    if not lines or lines[0].split()[:2] != ["Namespace", "Name"]:
        return []
    return sorted({parts[1] for line in lines[1:] if len(parts := line.split()) >= 2
                   and parts[0] == namespace and re.fullmatch(RESOURCE_NAME, parts[1])})


def pod_effect(raw, component, namespace, pod, node):
    if not named(raw, namespace, pod):
        return False
    placement = top_field(raw, "Node") or ""
    if placement.split("/", 1)[0] != node:
        return False
    if component == "containerd":
        if top_field(raw, "Status") != "Pending":
            return False
        return bool(re.search(
            r"(?m)^[ \t]+Warning[ \t]+FailedCreatePodSandBox[ \t]+[^\r\n]*\bkubelet\b"
            r"[^\r\n]*dial unix /run/containerd/containerd\.sock: connect: (?:no such file or directory|connection refused)",
            raw))
    return bool(re.search(r"(?m)^[ \t]+Warning[ \t]+NodeNotReady[ \t]+[^\r\n]*"
                          r"\bnode-controller[ \t]+Node is not ready[ \t]*$", raw))


def local_effect(ledger, node, component, info):
    rows = observed_rows(ledger)
    service_rows = [(e, raw) for e, raw in rows if e["tool"] == "CheckNodeServiceStatus"
                    and e["args"].get("node_name") == node and e["args"].get("service_name") == component]
    states = [state(raw, node, component) for _, raw in service_rows]
    if not states or any(s != "stopped" for s in states):
        return None
    status_refs = {e["step"] for e, _ in service_rows}
    node_rows = [(e, raw) for e, raw in rows if e["tool"] == "DescribeResource"
                 and e["args"].get("resource_type") in {"node", "nodes"}
                 and e["args"].get("name") == node]
    if not node_rows:
        info["next_checks"] = [check("DescribeResource", {"resource_type":"nodes","name":node},
            min(status_refs), "The same node reports a component-specific functional failure.",
            "The node observation does not corroborate the stopped component's functional effect.")]
        info["read_goal_kind"] = "local_link_test"
        info["next_check_obligations"] = ["M"]
        return None
    if len({raw for _,raw in node_rows}) != 1:
        return Finding(source_conflicts=frozenset(e["step"] for e,_ in node_rows)), Finding()
    node_entry, raw = node_rows[0]
    if top_field(raw,"Name") != node or not node_ready(raw,component):
        return None
    node_refs = {e["step"] for e,_ in node_rows}
    mechanism = Finding(frozenset(status_refs | node_refs))
    inventory = listed_pods(raw, ledger.namespace)
    seen = {}
    for e, pod_raw in rows:
        args = e["args"]
        if (e["tool"] == "DescribeResource" and args.get("resource_type") in {"pod","pods"}
                and args.get("namespace") == ledger.namespace and args.get("name") in inventory):
            seen.setdefault(args["name"], []).append((e,pod_raw))
    witnesses, conflicts = {}, set()
    for name, reads in seen.items():
        if len({raw for _,raw in reads}) != 1:
            conflicts.update(e["step"] for e,_ in reads)
        elif pod_effect(reads[0][1], component, ledger.namespace, name, node):
            witnesses[name] = sorted(e["step"] for e,_ in reads)
    if conflicts:
        return mechanism, Finding(source_conflicts=frozenset(conflicts))
    if not witnesses:
        info["next_checks"] = [check("DescribeResource", {"resource_type":"pods","namespace":ledger.namespace,
            "name":name}, node_entry["step"], "A Pod listed on the affected node records the matching functional failure.",
            "The Pod observation does not corroborate this component effect.") for name in inventory if name not in seen]
        info["read_goal_kind"] = "local_link_test"
        info["next_check_obligations"] = ["L"]
        return mechanism, Finding()
    refs = mechanism.positive | frozenset(r for rs in witnesses.values() for r in rs)
    info["component_effect"] = {"node":node,"component":component,
        "scope":"captured_node_function_and_bound_pod_effect", "pod_witnesses":witnesses,
        "refs":sorted(refs),"limits":["not_request_bound","not_complete_component_or_network_exclusion"]}
    return mechanism, Finding(refs)

def component_candidate(ledger, proposal):
    """Current runtime validator independent of legacy scheduler-only rules."""
    from asrs_decision import Candidate
    cause, target = proposal["root_cause"], proposal["fault_object"]
    component = COMPONENT_CAUSES[cause]
    ident = cause+"@"+target
    b = m = l = x = Finding()
    info = {"validator":"snapshot_component", "link_scope":"captured_node_component_effect",
            "coverage":"unverified", "next_checks":[],
            "coverage_limits":["not_request_bound","complete_component_and_network_exclusion_unverified"]}
    if not target.startswith("node/") or not re.fullmatch(RESOURCE_NAME,target[5:]):
        return Candidate(ident,"snapshot",b,m,l,x),info
    node = target[5:]
    readings = [(e["step"], state(raw,node,component)) for e,raw in observed_rows(ledger)
                if e["tool"] == "CheckNodeServiceStatus" and e["args"].get("node_name") == node
                and e["args"].get("service_name") == component]
    known = {ref for ref, value in readings if value}
    if known:
        b = Finding(frozenset(known))
    states = {value for _,value in readings}
    info["instance_states"] = sorted(value for value in states if value)
    if len(states) > 1:
        m = Finding(source_conflicts=frozenset(ref for ref,_ in readings))
    elif states == {"stopped"}:
        effect = local_effect(ledger,node,component,info)
        if effect is not None:
            m,l = effect
            component_state_discrimination(ledger, node, cause, b, m, l, info)
    return Candidate(ident,"snapshot",b,m,l,x),info


def component_certificate_read_plan(ledger, candidate, info, registry, attempted, remaining, strategy):
    """Admit fixed component-state tests only on an independently bound node.

    Unlike free-form model read offers, component names come from the finite
    validator catalogue. The target node must already have a positively
    identified stopped service, corroborated Node effect and bound Pod effect.
    Never inspect unqueried cache keys or invent arbitrary resource identities.
    """
    import json
    from cdea import Action, Branch, Question, select
    from cdea_actions import validated_arguments

    cause, target = candidate.identity.split("@", 1)
    detail = info.get("component_discrimination", {})
    if (cause not in COMPONENT_CAUSES or not target.startswith("node/")
            or not all(candidate.conditions[k] == "supported" for k in "BML")
            or candidate.conditions["X"] != "unknown"
            or detail.get("scope") != "captured_same_node_stopped_service_predicates"
            or detail.get("adverse") != [] or detail.get("operation_peer") not in detail.get("missing", ())):
        return None, None
    node = target[5:]
    if not re.fullmatch(RESOURCE_NAME, node):
        return None, None
    own = COMPONENT_CAUSES[cause]
    anchors = [(entry, step) for entry, step in zip(ledger.entries, ledger.steps, strict=True)
               if entry["step"] in candidate.binding.positive
               and entry["tool"] == "CheckNodeServiceStatus"
               and entry["status"] == "observed"
               and entry["args"].get("node_name") == node
               and entry["args"].get("service_name") == own
               and isinstance(step.observation, str) and state(step.observation, node, own) == "stopped"]
    if not anchors or info.get("component_effect", {}).get("node") != node:
        return None, None
    missing = {detail["operation_peer"]}
    if missing != set(COMPONENT_CAUSES) - {cause}:
        return None, None
    actions, wires = [], {}
    for rival in sorted(missing):
        tool = "CheckNodeServiceStatus"
        args = validated_arguments(tool, {"node_name": node, "service_name": COMPONENT_SERVICES[rival]},
                                   registry, ledger.namespace)
        if args is None:
            continue
        signature = json.dumps([tool, args], sort_keys=True)
        actions.append(Action(signature, frozenset({rival})))
        wires[signature] = {"tool": tool, "arguments": args}
    # The direct peer is mandatory for the finite runtime-operation domain.
    plan = select(Question("Read the missing same-node direct runtime-operation peer status",
        (Branch("component_discrimination", frozenset(missing), "Re-evaluate explicit running-state counterwitnesses", True),)),
        set(), actions, attempted, remaining, strategy)
    plan["component_certificate_read"] = {"missing_predicates": len(missing),
        "admitted_predicates": len(actions), "anchor_count": len(anchors),
        "scope": "captured_runtime_operation_provider_state_predicates"}
    plan["read_goal_scope"] = "bounded_component_certificate_batch_not_verified_condition"
    return plan, wires.get(plan["selected"])
