"""Snapshot-only ASRS validators. Never use benchmark labels or request receipts.

Quota linkage here means captured controller creation rejection -> replica
shortfall, not attribution to a historical user request. Coverage of other
faults is not established by an event message or a static rule list.
"""
from decimal import Decimal
import re

from asrs_decision import Candidate, Finding
from asrs_scheduling import CAUSES as SCHEDULING_CAUSES, scheduling_conditions
from asrs_workload import SERVICE_CAUSES, STARTUP_CAUSES, service_conditions, startup_conditions
from asrs_runtime_faults import CAUSES as RUNTIME_CAUSES, runtime_conditions, MEMORY_LIMIT
from asrs_performance import CAUSES as PERFORMANCE_CAUSES, performance_conditions, performance_proposals

QUOTA_CAUSES = {
    "namespace_cpu_quota_exceeded",
    "namespace_memory_quota_exceeded",
    "namespace_pod_quota_exceeded",
}


def describe_sources(observed, namespace, kinds, name):
    return [row for row in observed.values() if row.tool == "DescribeResource"
            and row.arguments.get("namespace") == namespace
            and row.arguments.get("resource_type") in kinds
            and row.arguments.get("name") == name]


ACCOUNT_CAUSE = "missing_service_account"
CREATION_CAUSES = QUOTA_CAUSES | {ACCOUNT_CAUSE}


def creation_view(ledger, *, workload=None):
    """Bind recorded Deployment and active ReplicaSet before classifying events."""
    from quota_scope import observations
    from creation_failure import observed_creation, creation_readout, describe_field, DEPLOYMENTS, REPLICASETS

    namespace = ledger.namespace
    observed = observations(ledger)
    info = {"link_scope": "captured_replica_shortfall", "coverage": "unverified",
            "next_checks": [], "coverage_limits": [
                "no_validated_complete_competitor_universe",
                "no_attempt_bound_quota_and_account_inventory"]}
    view = {"binding": Finding(), "controller_conflicts": frozenset(), "observed": observed,
            "info": info, "shortfall": False, "readout": None}
    names = {row.arguments["name"] for row in observed.values()
             if row.tool == "DescribeResource" and row.arguments.get("namespace") == namespace
             and row.arguments.get("resource_type") in DEPLOYMENTS and row.arguments.get("name")}
    if workload is not None:
        names &= {workload}
    conflicts = {row.id for name in names
                 if len({r.text for r in describe_sources(observed, namespace, DEPLOYMENTS, name)}) > 1
                 for row in describe_sources(observed, namespace, DEPLOYMENTS, name)}
    if conflicts:
        view["binding"] = Finding(source_conflicts=frozenset(conflicts))
        info["reason"] = "conflicting_deployment_observations"
        return view
    bindings = [binding for name in sorted(names)
                if (binding := observed_creation(observed, "single_observed_snapshot", namespace, name))]
    if len(bindings) != 1:
        info["reason"] = "unique_failed_workload_not_bound"
        return view
    active, = bindings
    ref = active["deployment_observation"]
    info.update(deployment=active["workload"], replicaset=active["replicaset"])
    replicas = describe_sources(observed, namespace, REPLICASETS, active["replicaset"])
    if len({row.text for row in replicas}) > 1:
        refs = frozenset(row.id for row in replicas)
        view.update(binding=Finding(source_conflicts=refs), controller_conflicts=refs)
        info["reason"] = "conflicting_replicaset_observations"
        return view
    if not replicas:
        info["next_checks"] = [{"tool": "DescribeResource",
            "arguments": {"namespace": namespace, "resource_type": "replicaset", "name": active["replicaset"]},
            "basis": ref, "supports": "The active ReplicaSet records scoped creation rejection.",
            "challenges": "The active ReplicaSet does not establish the proposed rejection."}]
        info["read_goal_kind"] = "local_link_test"
        info["next_check_obligations"] = ["B","M","L"]
        return view
    rs = replicas[-1]
    if (describe_field(rs.text, "Name") != active["replicaset"]
            or describe_field(rs.text, "Namespace") != namespace
            or describe_field(rs.text, "Controlled By") != f"Deployment/{active['workload']}"):
        info["reason"] = "replicaset_owner_not_bound"
        return view
    refs = frozenset({ref, rs.id})
    count = re.fullmatch(r"(\d+) current / (\d+) desired", describe_field(rs.text, "Replicas") or "")
    view.update(binding=Finding(refs), deployment=observed[ref], replica=rs,
                readout=creation_readout(observed, active),
                shortfall=bool(count and int(count[1]) < int(count[2]) == active["desired_replicas"]))
    return view


def configured_account(view):
    def one(raw):
        matches = re.findall(r"(?m)^[ \t]+Service Account:[ \t]*([a-z0-9](?:[-a-z0-9.]*[a-z0-9])?)[ \t]*$", raw)
        return matches[0] if len(matches) == 1 else None

    if "deployment" not in view or "replica" not in view:
        return None
    account = one(view["deployment"].text)
    return account if account and account == one(view["replica"].text) else None


def event_age_interval(line):
    """Conservative relative age range in a single ReplicaSet event view.

    The leading age is the last displayed occurrence; an aggregated event
    still has no stable attempt identity. No ordering across captures.
    """
    match = re.match(r"^\s*Warning\s+FailedCreate\s+((?:\d+[dhms])+)\s+", line)
    if not match:
        return None
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1}
    parts = re.findall(r"(\d+)([dhms])", match[1])
    widths = [units[unit] for _, unit in parts]
    if any(a <= b for a, b in zip(widths, widths[1:])):
        return None
    seconds = sum(int(value) * width for (value, _), width in zip(parts, widths))
    return [max(0, seconds - widths[-1]), seconds + widths[-1]]


def latest_observed(events):
    """Earlier displayed events stay evidence of M, not current L.

    Missing or overlapping ages do not establish temporal order. A newer
    unknown mechanism still blocks the inference that the old one persists.
    """
    recent = []
    for event in events:
        age = event["last_displayed_age_seconds"]
        older = age is not None and any(
            other["last_displayed_age_seconds"] is not None
            and age[0] > other["last_displayed_age_seconds"][1]
            for other in events if other is not event)
        event["definitely_older_than_an_observed_rejection"] = older
        if not older:
            recent.append(event)
    return recent


def creation_mechanisms(view, namespace):
    """Classify explicit rejections; never infer an omitted mechanism is absent."""
    from quota_scope import ATTEMPT
    from predicates import QUOTA_DIMENSIONS, quota_events
    account = configured_account(view)
    dimensions, events = set(), []
    if not view["readout"]:
        return dimensions, account, events
    for line in view["readout"]["failed_create"]:
        attempt = ATTEMPT.search(line)
        exceeded = set()
        for event in quota_events(line) if attempt else ():
            values = [Decimal(event[k]) for k in ("requested", "used", "hard")]
            if not event["exceeds"] or values[0] <= 0 or min(values[1:]) < 0:
                continue
            if event["dimension"] in QUOTA_DIMENSIONS["namespace_pod_quota_exceeded"] and any(v % 1 for v in values):
                continue
            exceeded.add(event["dimension"])
        dimensions.update(exceeded)
        matches = {cause for cause in QUOTA_CAUSES if exceeded & QUOTA_DIMENSIONS[cause]}
        absent = re.search(r'serviceaccount\s+"([^"]+)"\s+not found', line, re.I)
        lookup = re.search(r"service account ([a-z0-9.-]+)/([a-z0-9.-]+)", line, re.I)
        if attempt and account and absent and lookup and absent[1] == account and lookup.groups() == (namespace, account):
            matches.add(ACCOUNT_CAUSE)
        events.append({"pod_name_in_event": attempt[1] if attempt else None, "attempt_identity": "unverified",
                       "mechanisms": sorted(matches), "quota_dimensions": sorted(exceeded),
                       "last_displayed_age_seconds": event_age_interval(line),
                       "source": view["replica"].id})
    return dimensions, account, events


def capture_context(view, namespace, account):
    """Report current snapshot observations without elevating them to attempt proof."""
    from creation_failure import describe_field
    quota_refs, account_refs = set(), set()
    for row in view["observed"].values():
        args = row.arguments
        if args.get("namespace") != namespace:
            continue
        kind = args.get("resource_type")
        if (row.tool == "GetResources" and kind in {"resourcequota", "resourcequotas"}
                and not args.get("name") and not args.get("label_selector")
                and row.text.splitlines() and row.text.splitlines()[0].split()[:1] == ["NAME"]):
            quota_refs.add(row.id)
        if not account or kind not in {"serviceaccount", "serviceaccounts", "sa"}:
            continue
        if (row.tool == "DescribeResource" and args.get("name") == account
                and describe_field(row.text, "Name") == account
                and describe_field(row.text, "Namespace") == namespace):
            account_refs.add(row.id)
        elif row.tool == "GetResources" and not args.get("name") and not args.get("label_selector"):
            lines = row.text.splitlines()
            if lines and lines[0].split()[:2] == ["NAME", "SECRETS"]:
                if any(line.split()[:1] == [account] for line in lines[1:]):
                    account_refs.add(row.id)
    return {"scope": "capture_only", "quota_inventory_refs": sorted(quota_refs),
            "configured_account_present_refs": sorted(account_refs),
            "attempt_coverage": "unverified"}


def creation_conditions(ledger, proposal):
    from asrs_competitors import exclusion

    cause, target = proposal["root_cause"], proposal["fault_object"]
    namespace = ledger.namespace
    identity = f"{cause}@{target}"
    validator = "snapshot_account" if cause == ACCOUNT_CAUSE else "snapshot_quota"
    valid_target = (target.startswith("app/") and bool(target[4:]) if cause == ACCOUNT_CAUSE
                    else target == f"namespace/{namespace}")
    b = m = l = x = Finding()
    if not valid_target:
        return Candidate(identity, "snapshot", b, m, l, x), {
            "validator": validator, "link_scope": "captured_replica_shortfall", "coverage": "unverified",
            "reason": "fault_object_not_bound", "next_checks": []}
    view = creation_view(ledger, workload=target[4:] if cause == ACCOUNT_CAUSE else None)
    info = dict(view["info"], validator=validator)
    b = view["binding"]
    if view["controller_conflicts"]:
        m = l = Finding(source_conflicts=view["controller_conflicts"])
    if "replica" not in view:
        return Candidate(identity, "snapshot", b, m, l, x), info
    dimensions, account, events = creation_mechanisms(view, namespace)
    current = capture_context(view, namespace, account)
    recent = latest_observed(events)
    info.update(exceeded_dimensions=sorted(dimensions), configured_account=account,
                recorded_rejections=events, current_context=current,
                event_scope="one_active_controller_view_not_attempt_history")
    if cause == ACCOUNT_CAUSE and not account:
        b = Finding()
        info["reason"] = "configured_account_not_bound"
    elif cause == ACCOUNT_CAUSE:
        # A positive identity read can establish capture-time existence,
        # never presence at the earlier rejection attempt. Cache misses
        # remain unknown. Only strict competition investigation uses this.
        present = current["configured_account_present_refs"]
        if present:
            info["capture_counterwitness"] = {
                "kind": "configured_account_present_at_capture",
                "refs": sorted(set(present) | view["binding"].positive),
                "limit": "not_attempt_bound"}
        else:
            info["competition_next_checks"] = [{
                "tool": "DescribeResource",
                "arguments": {"namespace": namespace, "resource_type": "serviceaccount", "name": account},
                "basis": view["replica"].id,
                "supports": "The configured account is independently observed at capture.",
                "challenges": "The returned observation does not establish capture-time account existence."},
                {"tool": "GetResources",
                 "arguments": {"namespace": namespace, "resource_type": "serviceaccounts"},
                 "basis": view["replica"].id,
                 "supports": "The captured account inventory contains the configured identity.",
                 "challenges": "The inventory does not establish that identity at capture."}]
    if cause in QUOTA_CAUSES and b.positive:
        from asrs_quota_context import captured_quota_inventory
        from predicates import QUOTA_DIMENSIONS
        quota = captured_quota_inventory(view["observed"], namespace, b.positive, view["replica"].id)
        info["quota_capture_context"] = quota
        if quota["state"] == "cross_checked_displayed_inventory":
            if not set(quota["dimensions"]) & QUOTA_DIMENSIONS[cause]:
                info["capture_counterwitness"] = {
                    "kind": "dimension_absent_from_cross_checked_displayed_quota_inventory",
                    "refs": quota["refs"], "dimensions_checked": sorted(QUOTA_DIMENSIONS[cause]),
                    "limit": "displayed_capture_dimensions_only_not_attempt_bound"}
        elif quota["next_checks"]:
            info["graded_competition_next_checks"] = quota["next_checks"]
            info["graded_competition_all_required"] = True
    found = {mechanism for event in events for mechanism in event["mechanisms"]}
    latest = {mechanism for event in recent for mechanism in event["mechanisms"]}
    # Capture-time existence cannot refute an earlier missing-account event,
    # but that event alone cannot establish a current missing-account link.
    linked = set(latest) if view["shortfall"] else set()
    if current["configured_account_present_refs"]:
        linked.discard(ACCOUNT_CAUSE)
    # An unclassified most-recent rejection leaves the local association open.
    if any(not event["mechanisms"] for event in recent):
        linked.clear()
        info["link_limit"] = "unclassified_recent_rejection"
    info["historical_mechanisms"] = sorted(found)
    info["locally_linked_mechanisms"] = sorted(linked)
    refs = view["binding"].positive
    if cause in found and b.positive:
        m = Finding(refs)
        if cause in linked:
            l = Finding(refs)
        else:
            info.setdefault("link_limit", "current_link_not_established")
    # Only locally linked rivals count as positive rival evidence. Earlier
    # or unresolved rejections do not establish X in either direction.
    rivals = CREATION_CAUSES - {cause}
    supported = {rival: Finding(refs) for rival in rivals & linked}
    x = exclusion(rivals, supported)
    if cause in QUOTA_CAUSES and all(f.verdict == "supported" for f in (b,m,l)) and x.verdict == "unknown":
        from asrs_creation_certificate import derive
        derive(ledger,cause,view,events,recent,account,info)
    info["supported_rivals"] = sorted(supported)
    info["competitors"] = {rival: {"verdict": supported.get(rival, Finding()).verdict.value,
                                    "positive": sorted(supported.get(rival, Finding()).positive)}
                           for rival in sorted(rivals)}
    return Candidate(identity, "snapshot", b, m, l, x), info


def quota_conditions(ledger, proposal):
    return creation_conditions(ledger, proposal)


def component_conditions(ledger, proposal, component, rule):
    from quota_scope import observations
    identity = f"{proposal['root_cause']}@{proposal['fault_object']}"
    b = m = l = x = Finding()
    node = proposal["fault_object"].removeprefix("node/")
    info = {"validator": "snapshot_component", "link_scope": "unverified", "coverage": "unverified",
            "next_checks": []}
    if proposal["fault_object"] == node or not node:
        return Candidate(identity, "snapshot", b, m, l, x), info
    readings = {}
    for ref, row in observations(ledger).items():
        if (row.tool == "CheckNodeServiceStatus" and row.arguments.get("node_name") == node
                and row.arguments.get("service_name") == rule.component):
            status = component.service_state(row)
            if status:
                readings.setdefault(status, set()).add(ref)
    refs = frozenset().union(*readings.values())
    if refs:
        b = Finding(refs)
    info["instance_states"] = sorted(readings)
    scope = component.component_scope(ledger, proposal, rule)
    info["function_status"] = scope.details.get("function_status", "unknown")
    if len(readings) > 1:
        m = Finding(source_conflicts=refs)
    elif scope.status == "supported":
        m = Finding(frozenset(scope.refs))
    elif scope.status == "refuted":
        m = Finding(negative=frozenset(scope.refs))
    elif scope.status == "competing" and scope.refs:
        m = Finding(source_conflicts=frozenset(scope.refs))
    return Candidate(identity, "snapshot", b, m, l, x), info


def evaluate_snapshot(ledger, proposal, component, rules, *, observable=False):
    from asrs_component_effect import COMPONENT_CAUSES, component_candidate
    from asrs_code_defect import CAUSES as CODE_CAUSES, code_conditions
    cause = proposal["root_cause"]
    from asrs_proxy_observability import CAUSE as PROXY_CAUSE, candidate as proxy_candidate
    if cause == PROXY_CAUSE and observable:
        candidate, info = proxy_candidate(ledger, proposal)
    elif cause in COMPONENT_CAUSES:
        candidate, info = component_candidate(ledger, proposal)
    elif cause in CREATION_CAUSES:
        candidate, info = creation_conditions(ledger, proposal)
    elif cause in SCHEDULING_CAUSES:
        candidate, info = scheduling_conditions(ledger, proposal)
    elif cause in SERVICE_CAUSES:
        candidate, info = service_conditions(ledger, proposal)
    elif cause in STARTUP_CAUSES:
        candidate, info = startup_conditions(ledger, proposal, observable=observable)
    elif cause in RUNTIME_CAUSES:
        candidate, info = runtime_conditions(ledger, proposal, observable=observable)
    elif cause in PERFORMANCE_CAUSES:
        candidate, info = performance_conditions(ledger, proposal, observable=observable)
    elif cause in CODE_CAUSES and observable:
        candidate, info = code_conditions(ledger, proposal, observable=True)
    elif cause in rules:
        candidate, info = component_conditions(ledger, proposal, component, rules[cause])
    else:
        candidate = Candidate(f"{cause}@{proposal['fault_object']}", "snapshot",
                              Finding(), Finding(), Finding(), Finding())
        info = {"validator": "uncovered", "coverage": "unverified", "next_checks": []}
    # Known family membership is a bounded investigation domain, never a
    # certificate that every competing explanation has been enumerated.
    families = (CREATION_CAUSES, SCHEDULING_CAUSES, SERVICE_CAUSES,
                STARTUP_CAUSES, RUNTIME_CAUSES, PERFORMANCE_CAUSES)
    family = next((family for family in families if cause in family), frozenset())
    target = proposal["fault_object"]
    scope_key = None
    if family == CREATION_CAUSES:
        if info.get("deployment") and info.get("replicaset"):
            scope_key = ["creation", ledger.namespace, info["deployment"], info["replicaset"]]
    elif family in (SCHEDULING_CAUSES, SERVICE_CAUSES, STARTUP_CAUSES, RUNTIME_CAUSES):
        # App identity alone is insufficient when two Pods have different
        # observed states or belong to different controller instances.
        if info.get("pod") and info.get("replicaset"):
            scope_key = [info.get("link_scope"), ledger.namespace, target,
                         info["pod"], info["replicaset"]]
    elif family == PERFORMANCE_CAUSES:
        # The aggregate alert context does not bind an individual failure path.
        scope_key = None
    from asrs_component_effect import NODE_COMPONENTS
    if cause in NODE_COMPONENTS and target.startswith("node/") and candidate.binding.positive:
        family = NODE_COMPONENTS
        scope_key = ["node_component_context", target]
        info.setdefault("coverage_limits", ["complete_component_and_network_exclusion_unverified",
                                            "request_path_unverified"])
    findings = (candidate.binding, candidate.mechanism, candidate.linkage, candidate.exclusion)
    return candidate, dict(info, candidate=candidate.identity,
        competition_scope_key=scope_key, known_rival_causes=sorted(family - {cause}),
        conditions={k: {"verdict": f.verdict.value, "positive": sorted(f.positive),
                        "negative": sorted(f.negative), "source_conflicts": sorted(f.source_conflicts)}
                    for k, f in zip("BMLX", findings)})


def observed_proposals(ledger, *, observable=False):
    """Generate a bounded rival set from already admitted observations.

    This is not a complete hypothesis universe. It cannot use cache keys,
    metadata, case category, labels from the scorer, or unqueried resources.
    The same validators still have to bind and verify every candidate.
    """
    from asrs_scheduling import observed_rows
    from observation_helpers import service_arguments, named, resource_type
    identities = set()
    ns = ledger.namespace
    rows = observed_rows(ledger)
    services = {e["args"].get("name") for e, raw in rows
                if e["tool"] == "DescribeResource" and e["args"].get("namespace") == ns
                and service_arguments(e["args"]).get("resource_type") == "services"
                and named(raw, ns, e["args"].get("name"))}
    for ref, pod in ledger.facts("pod"):
        app = (pod.get("labels") or {}).get("app")
        if not isinstance(app, str) or not app:
            continue
        target = "app/" + app
        if pod["status"] == "Pending" and pod["scheduler_events"]:
            identities.update((cause, target) for cause in SCHEDULING_CAUSES)
        if pod["status"] == "Pending" and re.search(
                r"(?m)^[ \t]+Reason:[ \t]*(?:ErrImagePull|ImagePullBackOff)[ \t]*$", ledger.raw(ref)):
            identities.update((cause, target) for cause in STARTUP_CAUSES)
        raw = ledger.raw(ref)
        if pod["status"] == "Running" and re.search(r"(?m)^\s*Warning\s+Unhealthy\b", raw):
            identities.update((cause, target) for cause in RUNTIME_CAUSES - {MEMORY_LIMIT})
        if pod["status"] == "Pending" and re.search(r"OOMKilled|container init was OOM-killed", raw):
            identities.add((MEMORY_LIMIT, target))
        if pod["status"] == "Running" and app in services:
            identities.update((cause, target) for cause in SERVICE_CAUSES)
    for entry, raw in rows:
        args = entry["args"]
        name = args.get("name")
        if (entry["tool"] == "DescribeResource" and resource_type(args) == "deployments"
                and args.get("namespace") == ns and name and named(raw, ns, name)
                and re.search(r"ReplicaFailure\s+True\s+FailedCreate", raw)):
            identities.update((cause, "namespace/" + ns) for cause in QUOTA_CAUSES)
            identities.add((ACCOUNT_CAUSE, "app/" + name))
    from asrs_component_effect import COMPONENT_CAUSES, state
    for entry, raw in rows:
        args = entry["args"]
        node, service = args.get("node_name"), args.get("service_name")
        if (entry["tool"] == "CheckNodeServiceStatus" and node and service in COMPONENT_CAUSES.values()
                and state(raw, node, service) == "stopped"):
            identities.update((cause, "node/" + node) for cause in COMPONENT_CAUSES)
        if (observable and entry["tool"] == "CheckNodeServiceStatus" and node
                and service == "kube-proxy" and state(raw, node, service) == "stopped"):
            from asrs_proxy_observability import CAUSE as PROXY_CAUSE
            identities.add((PROXY_CAUSE, "node/" + node))
    identities.update((p["root_cause"], p["fault_object"]) for p in performance_proposals(ledger,observable=observable))
    return [{"root_cause": cause, "fault_object": target}
            for cause, target in sorted(identities)]


def evaluate_snapshot_candidates(ledger, proposals, component, rules, *, observable=False):
    """Keep the draft untouched; assess observed rivals as additional guards."""
    proposals = list(proposals)
    supplied = {(p["root_cause"], p["fault_object"]) for p in proposals}
    rows = [(proposal, "draft") for proposal in proposals]
    rows.extend((proposal, "observed") for proposal in observed_proposals(ledger,observable=observable)
                if (proposal["root_cause"], proposal["fault_object"]) not in supplied)
    evaluated = []
    for proposal, source in rows:
        candidate, info = evaluate_snapshot(ledger, proposal, component, rules, observable=observable)
        evaluated.append((candidate, dict(info, candidate_source=source)))
    return evaluated
