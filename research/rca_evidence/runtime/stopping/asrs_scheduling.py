"""Conservative placement verification from admitted Cloud-OpsBench observations.

This establishes a local Pending Pod placement explanation at capture, not an
exhaustive list of scheduler plugins or a request-level causal chain. Counts in
a scheduler event are corroboration, not a partition unless the independently
verified node sets really partition the domain. No case labels are read.
"""
from decimal import Decimal
import re

from asrs_decision import Candidate, Finding
from asrs_competitors import exclusion
from asrs_placement_sets import placement_summary, anti_affinity_witnesses
from evidence_ledger import deployment_manifest
from placement_observations import (displayed_values, parse_tolerations, parse_node_taints, tolerated,
                                    deployment_affinity, match_requirement)
from observation_helpers import field, label_map, resource_type, named, cluster_snapshot

CORDON = "node_cordon_mismatch"
SELECTOR = "node_selector_mismatch"
TAINT = "taint_toleration_mismatch"
CPU = "cpu_capacity_mismatch"
MEMORY = "memory_capacity_mismatch"
AFFINITY = "node_affinity_mismatch"
ANTI = "pod_anti_affinity_conflict"
CAUSES = frozenset({CORDON, SELECTOR, TAINT, CPU, MEMORY, AFFINITY, ANTI})
CORDON_TAINT = "node.kubernetes.io/unschedulable"
EVENT_PATTERNS = {
    CORDON: r"(\d+) node\(s\) were unschedulable",
    SELECTOR: r"(\d+) node\(s\) didn't match Pod's node affinity/selector",
    TAINT: r"(\d+) node\(s\) had untolerated taint \{([^}]+)\}",
    CPU: r"(\d+) Insufficient cpu",
    MEMORY: r"(\d+) Insufficient memory",
    ANTI: r"(\d+) node\(s\) didn't match pod anti-affinity rules",
}


def event_counts(restrictions):
    counts = {}
    taints = []
    unknown = []
    # The legacy ledger splits only "node(s)" clauses. CPU/memory clauses
    # have no such token; split those too without breaking a taint payload.
    for part in re.split(r",\s*(?=\d+\s+(?:node\(s\)|Insufficient\s))", ", ".join(restrictions), flags=re.I):
        for cause, pattern in EVENT_PATTERNS.items():
            match = re.fullmatch(pattern, part.strip().rstrip("."), re.I)
            if match:
                counts[cause] = counts.get(cause, 0) + int(match[1])
                if cause == TAINT:
                    taints.append(match[2])
                break
        else:
            unknown.append(part)
    return counts, taints, unknown


def quantity(raw, resource):
    if not isinstance(raw, str):
        return None
    if resource == "cpu":
        match = re.fullmatch(r"(\d+(?:\.\d+)?)(m)?", raw)
        if not match:
            return None
        return Decimal(match[1]) / (1000 if match[2] else 1)
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([KMGTPE]i|[kMGTPE])?", raw)
    if not match:
        return None
    amount, unit = match.groups()
    if not unit:
        return Decimal(amount)
    order = "KMGTPE".index(unit[0].upper()) + 1
    return Decimal(amount) * (1024 if unit.endswith("i") else 1000) ** order


def request_lower_bound(raw, resource):
    """Max explicit container request; valid lower bound even with init/overhead."""
    values = []
    for block in re.finditer(r"(?m)^([ \t]+)Requests:[ \t]*\r?\n((?:\1[ \t]+[^\r\n]+\r?\n)+)", raw):
        found = re.findall(rf"(?m)^[ \t]*{resource}:[ \t]*(\S+)[ \t]*$", block[2])
        if len(found) == 1 and (value := quantity(found[0], resource)) is not None:
            values.append(value)
    return max(values, default=None)


def allocatable(node, resource):
    keys = [node[key] for key in ("allocatable", "allocatable_resources") if key in node]
    values = [quantity(value.get(resource), resource) if isinstance(value, dict) else None for value in keys]
    return values[0] if values and values[0] is not None and all(v == values[0] for v in values) else None


def node_balance(raw, node, resource):
    """Match the resource record to the same node/labels/taints/capacity."""
    if field(raw, "Name") != node["name"] or field(raw, "Unschedulable") != "false":
        return None
    taints = displayed_values(raw, "Taints")
    labels = displayed_values(raw, "Labels")
    if taints is None or sorted(taints) != sorted(node["taints"]):
        return None
    if not labels or label_map(",".join(labels)) != node["labels"]:
        return None
    values = displayed_values(raw, "Allocatable") or []
    caps = [line.split(":", 1)[1].strip() for line in values if line.startswith(resource + ":")]
    section = re.search(r"(?ms)^Allocated resources:[ \t]*\n(.*?)(?=^[A-Za-z][^\n]*?:|\Z)", raw)
    used = re.findall(rf"(?m)^[ \t]+{resource}[ \t]+(\S+)[ \t]+\(", section[1]) if section else []
    if len(caps) != 1 or len(used) != 1:
        return None
    cap, requests = quantity(caps[0], resource), quantity(used[0], resource)
    if cap is None or requests is None or cap != allocatable(node, resource) or requests > cap:
        return None
    return cap - requests


def observed_rows(ledger):
    return [(e, step.observation) for e, step in zip(ledger.entries, ledger.steps, strict=True)
            if e["status"] == "observed" and isinstance(step.observation, str)]


def descriptions(rows, namespace, kind, name):
    return [(e["step"], raw) for e, raw in rows if e["tool"] == "DescribeResource"
            and resource_type(e["args"]) == kind and e["args"].get("name") == name
            and (e["args"].get("namespace") in (None, "", namespace) if kind in ("node", "nodes")
                 else e["args"].get("namespace") == namespace)]


def same_read(rows):
    return rows[-1] if rows and len({raw for _, raw in rows}) == 1 else (None, None)


def check(tool, arguments, basis, support, challenge):
    return {"tool": tool, "arguments": arguments, "basis": basis,
            "supports": support, "challenges": challenge}


def defer_inventory_discovery(events, raw):
    """Defer speculative inventory for a stable, unclassified Pod-level reason.

    Keep explicit selector evidence, counted node restrictions (including
    unfamiliar ones), mixed reasons and changing reports investigable.
    This limits automatic offers only. It supplies no negative evidence.
    """
    if (not events or any(event != events[0] for event in events)
            or displayed_values(raw, "Node-Selectors") != []):
        return False
    reasons = events[0]["restrictions"]
    counts, _, unknown = event_counts(reasons)
    if counts or len(unknown) != 1 or len(reasons) != 1:
        return False
    reason = unknown[0].strip()
    return bool(re.match(r"^pod\s+\w", reason, re.I)
                and not re.search(r"[,;]|\b\d+\b|\bnodes?\b", reason, re.I))


def scheduling_conditions(ledger, proposal):
    cause, target = proposal["root_cause"], proposal["fault_object"]
    identity = f"{cause}@{target}"
    namespace = ledger.namespace
    b = m = l = x = Finding()
    info = {"validator": "snapshot_scheduling", "link_scope": "captured_pending_pod_placement",
            "coverage": "unverified", "next_checks": [], "coverage_limits": [
                "scheduler_plugin_universe_not_validated", "attempt_time_node_state_not_verified"]}

    def finish():
        return Candidate(identity, "snapshot", b, m, l, x), info

    if not target.startswith("app/") or not target[4:]:
        info["reason"] = "application_not_bound"
        return finish()
    app = target[4:]
    rows = observed_rows(ledger)
    pods = {}
    for ref, pod in ledger.facts("pod"):
        if (pod.get("labels") or {}).get("app") == app:
            pods.setdefault(pod["name"], []).append((ref, pod))
    active = [(name, values) for name, values in pods.items()
              if any(p["status"] == "Pending" and p["scheduler_events"] for _, p in values)]
    if len(active) != 1:
        info["reason"] = "single_pending_pod_not_bound"
        if not active:
            from asrs_workload import discover_pod_checks
            discover_pod_checks(ledger, app, info)
        return finish()
    name, values = active[0]
    pod_ref, pod = values[-1]
    pod_reads = descriptions(rows, namespace, "pods", name)
    _, raw = same_read(pod_reads)
    if raw is None:
        if len(pod_reads) > 1:
            b = Finding(source_conflicts=frozenset(ref for ref, _ in pod_reads))
        info["reason"] = "pod_observation_unverified"
        return finish()
    owner = pod.get("owner") or ""
    if (not named(raw, namespace, name) or pod["status"] != "Pending"
            or field(raw, "Node") != "<none>" or not owner.startswith("ReplicaSet/")):
        info["reason"] = "pending_pod_state_or_owner_unverified"
        return finish()
    replica = owner.split("/", 1)[1]
    rs_reads = descriptions(rows, namespace, "replicasets", replica)
    rs_ref, rs = same_read(rs_reads)
    info["pod"] = name
    info["replicaset"] = replica
    if (not any(e["tool"] == "GetClusterConfiguration" for e in ledger.entries)
            and defer_inventory_discovery(pod["scheduler_events"], raw)):
        info["defer_inventory_basis"] = pod_ref
    if not rs_reads:
        info["next_checks"] = [check("DescribeResource", {"resource_type": "replicaset",
                "namespace": namespace, "name": replica}, pod_ref,
                "The observed Pod is owned by this application's ReplicaSet.",
                "The ReplicaSet does not establish the application identity.")]
        info["next_check_obligations"] = ["B"]
        # Cluster inventory is independently admissible from this Pending Pod.
        # The Advisor can plan both necessary reads together; ASRS retains its
        # conservative sequential binding-first next_checks contract.
        if ("defer_inventory_basis" not in info
                and not any(e["tool"] == "GetClusterConfiguration" for e in ledger.entries)):
            info["advisor_read_batch"] = info["next_checks"] + [check(
                "GetClusterConfiguration", {}, pod_ref,
                "The captured node inventory corroborates the scheduler event domain.",
                "The captured node inventory does not corroborate the scheduler event domain.")]
        return finish()
    if rs is None:
        b = Finding(source_conflicts=frozenset(ref for ref, _ in rs_reads))
        return finish()
    if not named(rs, namespace, replica) or field(rs, "Controlled By") != "Deployment/" + app:
        info["reason"] = "replicaset_application_binding_failed"
        return finish()
    b = Finding(frozenset({pod_ref, rs_ref}))
    clusters = [(e["step"], text) for e, text in rows if e["tool"] == "GetClusterConfiguration"]
    cluster_ref, cluster_raw = same_read(clusters)
    if not clusters:
        if "defer_inventory_basis" in info:
            # No recognized event count can activate a placement test below.
            # A nonempty cordon would fail count agreement, and with zero
            # cordons no other blocker can be activated by inventory alone.
            # Leave the draft unconfirmed and re-evaluate new observations.
            info["reason"] = "no_event_supported_inventory_test"
            info["native_condition_limits"] = {
                axis: "no_validated_native_path" for axis in "ML"}
            return finish()
        info["next_checks"] = [check("GetClusterConfiguration", {}, pod_ref,
                "The recorded nodes corroborate this Pod's scheduler restriction.",
                "The recorded nodes do not establish the proposed restriction.")]
        info["next_check_obligations"] = ["M","L"]
        return finish()
    if cluster_raw is None:
        m = l = Finding(source_conflicts=frozenset(ref for ref, _ in clusters))
        return finish()
    cluster = cluster_snapshot(cluster_raw)
    events = pod["scheduler_events"]
    if (not cluster or not cluster["nodes"] or not events or
            any(event != events[-1] for event in events) or events[-1]["nodes"] != cluster["count"]):
        info["reason"] = "node_inventory_and_scheduler_event_not_consistent"
        return finish()
    counts, reported_taints, unknown = event_counts(events[-1]["restrictions"])
    info.update(event_counts=counts, unclassified_restrictions=unknown)
    node_map = {n["name"]: n for n in cluster["nodes"]}
    domain = set(node_map)
    if any(n.get("status") != "Ready" for n in node_map.values()):
        info["reason"] = "node_readiness_not_verified"
        return finish()
    tolerations = parse_tolerations(raw)
    selector_fields = displayed_values(raw, "Node-Selectors")
    selector = label_map(",".join(selector_fields)) if selector_fields else ({} if selector_fields == [] else None)
    if selector is None or tolerations is None:
        info["reason"] = "effective_pod_restrictions_unverified"
        return finish()
    parsed = {name: parse_node_taints(node["taints"]) for name, node in node_map.items()}
    if any(value is None for value in parsed.values()):
        info["reason"] = "unrecognized_node_taints"
        return finish()

    cordoned = {name for name, taints in parsed.items() if any(
        key == CORDON_TAINT and effect == "NoSchedule" and not tolerated((key, value, effect), tolerations)
        for key, value, effect in taints)}
    # A partial cordon can be an ordinary captured placement constraint, not
    # an independently sufficient alternative. Do not assume a master role.
    if len(cordoned) != counts.get(CORDON, 0):
        info["reason"] = "cordon_event_count_not_corroborated"
        return finish()
    remaining = domain - cordoned
    # Explicit captured predicates, independent of event omission. These
    # counterwitnesses concern the displayed node domain only, not the
    # historical scheduling attempt or unobserved scheduler plugins.
    if remaining:
        clear = {
            SELECTOR: {n for n in remaining if all(
                node_map[n]["labels"].get(k) == v for k, v in selector.items())},
            TAINT: {n for n in remaining if all(
                effect not in {"NoSchedule", "NoExecute"} or key == CORDON_TAINT
                or tolerated((key, value, effect), tolerations)
                for key, value, effect in parsed[n])},
        }
        if cause in clear and clear[cause] == remaining:
            info["capture_counterwitness"] = {
                "kind": "captured_non_cordoned_domain_satisfies_" + cause,
                "nodes": sorted(remaining), "refs": sorted({pod_ref, rs_ref, cluster_ref}),
                "limit": "not_attempt_bound"}
    blockers = {key: set() for key in CAUSES}
    blockers[CORDON] = cordoned
    refs = {key: {pod_ref, rs_ref, cluster_ref} for key in CAUSES}
    if SELECTOR in counts:
        blockers[SELECTOR] = {n for n in remaining if selector and
                              any(node_map[n]["labels"].get(k) != v for k, v in selector.items())}
    if TAINT in counts:
        for name in remaining:
            for key, value, effect in parsed[name]:
                displayed = key + ": " + value
                if (effect in {"NoSchedule", "NoExecute"} and key != CORDON_TAINT
                        and not tolerated((key, value, effect), tolerations)
                        and displayed in reported_taints):
                    blockers[TAINT].add(name)
    missing_nodes = []
    for mechanism, resource in ((CPU, "cpu"), (MEMORY, "memory")):
        if mechanism not in counts or not remaining:
            continue
        request = request_lower_bound(raw, resource)
        if request is None or request <= 0:
            continue
        info[resource + "_request_lower_bound"] = str(request)
        for name in remaining:
            node = node_map[name]
            capacity = allocatable(node, resource)
            if capacity is not None and request > capacity:
                blockers[mechanism].add(name)
                continue
            node_reads = descriptions(rows, namespace, "nodes", name) + descriptions(rows, namespace, "node", name)
            node_ref, node_raw = same_read(node_reads)
            balance = node_balance(node_raw, node, resource) if node_raw else None
            if balance is not None and request > balance:
                blockers[mechanism].add(name)
                refs[mechanism].add(node_ref)
            elif not node_reads and mechanism == cause:
                missing_nodes.append(name)
    # Required affinity is available only from the Deployment template in
    # this tool interface. Even with owner binding and a matching event,
    # do not turn template affinity into proof of the effective Pod rule.
    if SELECTOR in counts and not selector:
        dep_reads = descriptions(rows, namespace, "deployments", app)
        dep_ref, dep = same_read(dep_reads)
        yaml_reads = [(e["step"], text) for e, text in rows if e["tool"] == "GetAppYAML"
                      and e["args"].get("app_name") == app]
        yaml_ref, manifest = same_read(yaml_reads)
        if dep and named(dep, namespace, app) and field(dep, "NewReplicaSet").split()[:1] == [replica] and manifest:
            terms = deployment_affinity(manifest, namespace, app)
            if isinstance(terms, list) and terms:
                try:
                    clauses = [term["matchExpressions"] for term in terms if not term.get("matchFields")]
                    if len(clauses) == len(terms) and all(isinstance(clause, list) and clause for clause in clauses):
                        blockers[AFFINITY] = {n for n in remaining if not any(
                            all([match_requirement(node_map[n]["labels"], expression) for expression in clause])
                            for clause in clauses)}
                        refs[AFFINITY].update((dep_ref, yaml_ref))
                except (ValueError, TypeError, KeyError, AttributeError):
                    blockers[AFFINITY].clear()
        elif cause == AFFINITY:
            if not dep_reads:
                info["next_checks"] = [check("DescribeResource", {"resource_type": "deployment",
                        "namespace": namespace, "name": app}, rs_ref,
                        "This Deployment owns the active ReplicaSet.",
                        "This Deployment does not establish the active template.")]
            elif dep and not yaml_reads:
                info["next_checks"] = [check("GetAppYAML", {"app_name": app}, dep_ref,
                        "The active Deployment template has a required node affinity rule.",
                        "The template does not establish the proposed node affinity rule.")]
    if ANTI in counts:
        dep_reads = descriptions(rows, namespace, "deployments", app)
        dep_ref, dep = same_read(dep_reads)
        yaml_reads = [(e["step"], text) for e, text in rows if e["tool"] == "GetAppYAML"
                      and e["args"].get("app_name") == app]
        yaml_ref, manifest = same_read(yaml_reads)
        if dep and named(dep, namespace, app) and field(dep, "NewReplicaSet").split()[:1] == [replica] and manifest:
            spec = deployment_manifest(manifest, namespace, app)
            template = (spec or {}).get("template", {})
            spec = template.get("spec", {}) if isinstance(template, dict) else {}
            affinity = spec.get("affinity", {}) if isinstance(spec, dict) else {}
            anti = affinity.get("podAntiAffinity", {}) if isinstance(affinity, dict) else {}
            terms = anti.get("requiredDuringSchedulingIgnoredDuringExecution") if isinstance(anti, dict) else None
            placed = []
            for other_ref, other in ledger.facts("pod"):
                other_name = other["name"]
                if other_name == name or other["status"] != "Running" or not other.get("labels"):
                    continue
                other_reads = descriptions(rows, namespace, "pods", other_name)
                _, other_raw = same_read(other_reads)
                if not other_raw or not named(other_raw, namespace, other_name):
                    continue
                node = field(other_raw, "Node").split("/", 1)[0]
                if node in node_map:
                    placed.append({"node": node, "labels": other["labels"], "ref": other_ref})
            try:
                witnessed = anti_affinity_witnesses(terms, {n: v["labels"] for n, v in node_map.items()},
                                                   placed, namespace)
            except (TypeError, ValueError, KeyError, AttributeError):
                witnessed = {}
            blockers[ANTI] = set(witnessed) & remaining
            if blockers[ANTI]:
                refs[ANTI].update({dep_ref, yaml_ref})
                for node in blockers[ANTI]:
                    refs[ANTI].update(witnessed[node])
                info["anti_affinity_witness_refs"] = {node: sorted(witnessed[node]) for node in sorted(blockers[ANTI])}
        elif cause == ANTI:
            if not dep_reads:
                info["next_checks"] = [check("DescribeResource", {"resource_type": "deployment",
                        "namespace": namespace, "name": app}, rs_ref,
                        "This Deployment identifies the active ReplicaSet.",
                        "The Deployment does not identify the active ReplicaSet.")]
            elif dep and not yaml_reads:
                info["next_checks"] = [check("GetAppYAML", {"app_name": app}, dep_ref,
                        "The active template specifies required pod anti-affinity.",
                        "The template does not establish the proposed rule.")]
    info["placement_sets"] = placement_summary(remaining, blockers, template_only=(AFFINITY, ANTI, CORDON))
    info["blocked_nodes"] = {key: sorted(value) for key, value in sorted(blockers.items())}
    info["non_cordoned_nodes"] = sorted(remaining)
    # Capture-time placement domain is explicit, not an inferred
    # historical scheduler-plugin universe. Record partial cordon as
    # a contributor only when its witnessed set is a strict subset.
    info["placement_domain"] = {
        "nodes": sorted(domain), "cordoned_nodes": sorted(cordoned),
        "remaining_nodes": sorted(remaining), "refs": sorted({pod_ref, rs_ref, cluster_ref}),
        "scope": "captured_node_inventory_not_attempt"}
    if remaining:
        # Positive clearance checks for the two fully displayed predicates.
        # Resource request lower bounds and missing affinity fields are
        # intentionally NOT clearance witnesses.
        info["placement_predicate_witnesses"] = {
            key: {"clear_nodes": sorted(value), "refs": sorted({pod_ref, rs_ref, cluster_ref})}
            for key, value in clear.items()}
    if blockers[cause]:
        m = Finding(frozenset(refs[cause]))
    # These three predicates are explicitly observed on every captured
    # node. This is a finite predicate domain, NOT all scheduler plugins.
    # Compute independently of scheduler-reported counts/omissions.
    captured_blocks = {
        CORDON: cordoned,
        SELECTOR: {n for n in domain if any(node_map[n]["labels"].get(k) != v
                                           for k, v in selector.items())},
        TAINT: {n for n in domain if any(
            effect in {"NoSchedule", "NoExecute"} and not (key == CORDON_TAINT and effect == "NoSchedule")
            and not tolerated((key, value, effect), tolerations)
            for key, value, effect in parsed[n])},
    }
    # A restriction on survivors alone cannot disprove the restriction
    # which removed the other nodes. Recheck fully displayed predicates
    # against the original inventory, including every cordoned node.
    # Opt-in acquisition policy only. Leave the historical ASRS
    # interpretation of linkage on the residual domain unchanged.
    require_full = getattr(ledger, "require_full_placement_domain", False)
    if require_full and cordoned and remaining:
        info["displayed_removal_witnesses"] = {
            k: sorted(nodes - set().union(*(v for other, v in captured_blocks.items() if other != k)))
            for k, nodes in captured_blocks.items()
        }
    # A local single-cause witness requires a matching scheduler event count
    # and an independently sufficient verified set, without unclassified
    # non-cordon restrictions. Affinity template-only evidence remains M.
    supported = set()
    if cordoned == domain and set(counts) == {CORDON} and not unknown:
        supported.add(CORDON)
    if remaining and not unknown:
        for mechanism in (SELECTOR, TAINT, CPU, MEMORY):
            if (blockers[mechanism] == remaining and counts.get(mechanism) == len(remaining)
                    and not (set(counts) - {CORDON, mechanism})):
                if require_full and mechanism in captured_blocks and captured_blocks[mechanism] != domain:
                    info["link_limit"] = "residual_coverage_only"
                    continue
                supported.add(mechanism)
    if cause in supported:
        l = Finding(frozenset(refs[cause]))
    predicate_causes = frozenset(captured_blocks)
    info["captured_placement_predicates"] = {
        "nodes": sorted(domain), "refs": sorted({pod_ref, rs_ref, cluster_ref}),
        "blocked": {k: sorted(v) for k, v in captured_blocks.items()},
        "scope": "captured_effective_selector_taint_cordon_predicates"}
    if cause in predicate_causes and cause in supported and captured_blocks[cause] == domain:
        # Other predicates must be clear throughout the domain, except a
        # partial cordon may contribute without being independently sufficient.
        others = predicate_causes - {cause}
        clear = {k: domain - captured_blocks[k] for k in others}
        # For the taint lead, independently corroborate the reported taint
        # identity on every node, including a partially cordoned node.
        taint_matches = cause != TAINT or all(any(
            effect in {"NoSchedule", "NoExecute"} and not (key == CORDON_TAINT and effect == "NoSchedule")
            and not tolerated((key, value, effect), tolerations) and key + ": " + value in reported_taints
            for key, value, effect in parsed[n]) for n in domain)
        if taint_matches and all(v and (k == CORDON or v == domain) for k, v in clear.items()):
            info["bounded_discrimination"] = {
                "domain": "captured_effective_selector_taint_cordon_predicates",
                "coverage_refs": sorted({pod_ref, rs_ref, cluster_ref}),
                "predicate_causes": sorted(predicate_causes),
                "outside_domain_causes": sorted(CAUSES - predicate_causes),
                "nodes": sorted(domain),
                "lead_blocked_nodes": sorted(captured_blocks[cause]),
                "rival_counterwitnesses": {
                    k: {"predicate": "explicit_captured_predicate_not_independently_sufficient",
                        "clear_nodes": sorted(v), "refs": sorted({pod_ref, rs_ref, cluster_ref})}
                    for k, v in sorted(clear.items())},
                "limits": ["captured_node_inventory_only", "other_scheduler_plugins_unverified",
                           "not_same_scheduling_attempt_or_global_exclusion"]}
    # Capacity lower-bound impossibility on EVERY captured node is stronger
    # than a restriction on only the non-cordoned domain. It does not imply
    # that another resource dimension is sufficient or that all plugins clear.
    if cause in {CPU, MEMORY} and cause in supported and not captured_blocks[SELECTOR] and not captured_blocks[TAINT]:
        resource = "cpu" if cause == CPU else "memory"
        lower = request_lower_bound(raw, resource)
        caps = {n: allocatable(node_map[n], resource) for n in domain}
        if (lower is not None and lower > 0 and all(cap is not None and lower > cap for cap in caps.values())
                and domain - cordoned):
            predicates = {cause, CORDON, SELECTOR, TAINT}
            source_refs = sorted({pod_ref, rs_ref, cluster_ref})
            info["capacity_discrimination"] = {
                "resource": resource, "request_lower_bound": str(lower),
                "allocatable": {n: str(caps[n]) for n in sorted(domain)}, "refs": source_refs}
            info["bounded_discrimination"] = {
                "domain": "captured_absolute_capacity_and_placement_predicates",
                "coverage_refs": source_refs, "predicate_causes": sorted(predicates),
                "outside_domain_causes": sorted(CAUSES - predicates),
                "nodes": sorted(domain), "lead_blocked_nodes": sorted(domain),
                "rival_counterwitnesses": {
                    k: {"predicate": "explicit_captured_predicate_not_independently_sufficient",
                        "clear_nodes": sorted(domain - captured_blocks[k]), "refs": source_refs}
                    for k in sorted(predicates - {cause})},
                "limits": ["captured_absolute_allocatable_upper_bound_only",
                           "other_resource_dimension_and_scheduler_plugins_unverified",
                           "not_same_scheduling_attempt_or_global_exclusion"]}
    rivals = {key: Finding(frozenset(refs[key])) for key in supported - {cause}}
    x = exclusion(CAUSES - {cause}, rivals)
    info["locally_linked_mechanisms"] = sorted(supported)
    if cause in (AFFINITY, ANTI) and blockers[cause]:
        info["link_limit"] = "effective_pod_affinity_not_independently_observed"
    if not supported and info["placement_sets"]["joint_cover_only"]:
        info["link_limit"] = "joint_or_ambiguous_placement_blockers"
    if missing_nodes and counts.get(cause) == len(remaining) and not (set(counts) - {CORDON, cause}) and not unknown:
        info["next_checks"] = [check("DescribeResource", {"resource_type": "nodes",
                "namespace": namespace, "name": name}, cluster_ref,
                "The node's recorded request balance is below the Pod request lower bound.",
                "The recorded balance does not exclude this node under that lower bound.") for name in sorted(missing_nodes)]
        info["all_next_checks_required"] = True
        info["next_check_obligations"] = ["M","L"]
        if blockers[cause] | set(missing_nodes) == remaining:
            info["read_goal_kind"] = "local_link_test"
            # Only this complete observe-and-validate branch can close the
            # existing scoped capacity predicate. No generic credit for
            # node descriptions, inventory, or individually missing members.
            for offer in info["next_checks"]:
                offer["cdea_read_capability"] = {
                    "kind": "direct_discriminator", "axes": ["M", "L"],
                    "predicate": "bound_pod_node_balance_vs_request"}
    return finish()
