"""Compare placement capacity with observed domain conflicts, leaving incident order open."""

import re

from asrs_placement_sets import anti_affinity_witnesses, selector_matches
from asrs_scheduling import ANTI, CORDON, SELECTOR, event_counts
from cdea_scoped_checks import peer_selector, scoped_read, unique, wide
from evidence_ledger import deployment_manifest
from observation_helpers import field


def scope(ledger):
    """One observed pair on the very same Pending Pod. Ambiguity never picks a winner."""
    if ledger.state.get("conflicts") or ledger.state.get("conflicting_pods"):
        return None
    groups = {}
    for c, i in ledger.evaluated:
        cause, _, obj = c.identity.partition("@")
        key = i.get("competition_scope_key")
        if "conflict" in c.conditions.values() or i.get("unclassified_restrictions"):
            return None
        if (
            not key
            or i.get("validator") != "snapshot_scheduling"
            or i.get("candidate_source") != "observed"
            or not obj.startswith("app/")
            or not all(c.conditions.get(k) == "supported" for k in "BM")
            or "refuted" in c.conditions.values()
        ):
            continue
        g = groups.setdefault((tuple(key), obj, i.get("pod"), i.get("replicaset")), {})
        if cause in g:
            return None
        g[cause] = i
    if len(groups) != 1:
        return None
    (_, obj, pod, rs), g = next(iter(groups.items()))
    if set(g) not in ({CORDON, SELECTOR}, {CORDON, ANTI}):
        return None
    other = next(k for k in g if k != CORDON)
    info = g[other]
    dom = info.get("placement_domain")
    if not dom or dom != g[CORDON].get("placement_domain"):
        return None
    p = scoped_read(ledger, {"pods"}, pod)
    owner = scoped_read(ledger, {"replicasets"}, rs)
    cluster = unique(ledger.facts("cluster"))
    if not p or not owner or not cluster or not cluster[1]:
        return None
    facts = dict(ledger.facts("pod")).get(p[0], {})
    events = facts.get("scheduler_events", [])
    if (
        len(events) != 1
        or facts.get("status") != "Pending"
        or facts.get("owner") != "ReplicaSet/" + rs
        or field(owner[1], "Controlled By") != "Deployment/" + obj[4:]
    ):
        return None
    counts, _, unknown = event_counts(events[0]["restrictions"])
    nodes = {x["name"]: x["labels"] for x in cluster[1]["nodes"]}
    if (
        unknown
        or set(counts) != set(g)
        or len(nodes) != events[0]["nodes"]
        or set(nodes) != set(dom["nodes"])
        or set(dom["refs"]) != {p[0], owner[0], cluster[0]}
    ):
        return None
    return dict(
        other=other,
        app=obj[4:],
        pod=pod,
        rs=rs,
        p=p,
        owner=owner,
        info=info,
        nodes=nodes,
        disabled=set(dom["cordoned_nodes"]),
        refs=dom["refs"],
    )


def capacity_bound(replicas, labels, rule, domains):
    """Upper bound on self-repelling replicas under one fixed required rule."""
    if (
        type(replicas) != int
        or replicas <= 0
        or not domains
        or not all(isinstance(x, str) and x for x in domains)
    ):
        return None
    try:
        if not selector_matches(labels, rule):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return max(0, replicas - len(set(domains)))


def topology(l, s):
    dep = scoped_read(l, {"deployments"}, s["app"])
    template = unique((j, m) for j, m in l.facts("manifest") if m["name"] == s["app"])
    if not dep or not template or field(dep[1], "NewReplicaSet").split()[:1] != [s["rs"]]:
        return None, None
    j, m = template
    pred = peer_selector(m["affinity"], l.namespace)
    if not pred:
        return None, None
    selector, key = pred
    nodes = s["nodes"]
    domains = {n: v.get(key) for n, v in nodes.items()}
    if not all(isinstance(x, str) and x for x in domains.values()):
        return None, None
    term = m["affinity"]["podAntiAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"][0]
    spec = deployment_manifest(l.raw(j), l.namespace, s["app"])
    labels = spec["template"].get("metadata", {}).get("labels") if spec else None
    desired = unique(re.findall(r"^([1-9]\d*) desired \|", field(dep[1], "Replicas")))
    desired = int(desired) if desired else None
    rs_want = unique(re.findall(r"^\d+ current / ([1-9]\d*) desired$", field(s["owner"][1], "Replicas")))
    if not desired or rs_want != str(desired) or (m["replicas"] is not None and m["replicas"] != desired):
        return None, None
    if not isinstance(labels, dict):
        return None, None
    pending = dict(l.facts("pod")).get(s["p"][0], {}).get("labels") or {}
    if any(pending.get(k) != v for k, v in labels.items()):
        return None, None
    bound = capacity_bound(desired, labels, term["labelSelector"], domains.values())
    table = unique(wide(l, selector))
    if not table:
        return None, None
    basis, peers = table
    placed = []
    for name, ip, node in peers:
        result = scoped_read(l, {"pods"}, name)
        if result is False:
            return None, None
        if not result:
            continue
        r, raw = result
        pod = dict(l.facts("pod")).get(r, {})
        if (
            name == s["pod"]
            or node not in nodes
            or field(raw, "Node").split("/")[0] != node
            or field(raw, "IP") != ip
            or pod.get("status") != "Running"
            or not pod.get("labels")
        ):
            return None, None
        placed.append(dict(node=node, labels=pod["labels"], ref=r))
    try:
        witnesses = anti_affinity_witnesses([term], nodes, placed, l.namespace)
    except (ValueError, TypeError, KeyError, AttributeError):
        return None, None
    hit = set(witnesses)
    enabled = set(nodes) - s["disabled"]
    if not hit or not enabled or not hit & enabled:
        return None, None
    refs = set(s["refs"]) | {dep[0], j, basis} | {r for group in witnesses.values() for r in group}
    certificate = "self_capacity" if bound else "occupied_all" if hit == set(nodes) else "open"
    report = dict(
        kind="topology",
        refs=sorted(refs),
        domains=len(set(domains.values())),
        desired=desired,
        disabled=len(s["disabled"]),
        verified_disabled=len(s["disabled"] & hit),
        remaining=len(enabled),
        verified_remaining=len(enabled & hit),
        shortfall_lower_bound=bound,
        result=certificate,
        incident_order="unknown",
        strict_exclusion=False,
    )
    # Only an explicit witness on a missing domain can change the all-domain test.
    missing = set(domains.values()) - {domains[n] for n in hit}
    options = [name for name, ip, n in peers if domains.get(n) in missing and name != s["pod"]]
    target = unique(options) if len(missing) == 1 else None
    if not target or scoped_read(l, {"pods"}, target) is not None:
        return report, None
    return report, (basis, target)
