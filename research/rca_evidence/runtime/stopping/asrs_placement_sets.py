"""Independent, label-blind placement evidence set operations.

A cover uses witnessed blocked nodes only. Minimality is relative to those
witnesses, never a counterfactual proof or evidence of scheduler completeness.
"""
from itertools import combinations


def minimal_covers(domain, blockers):
    domain = set(domain)
    if not domain:
        return []
    available = sorted(key for key, nodes in blockers.items() if set(nodes) & domain)
    covers = []
    for size in range(1, len(available) + 1):
        for group in combinations(available, size):
            keys = set(group)
            if any(set(cover) <= keys for cover in covers):
                continue
            if domain <= set().union(*(set(blockers[key]) for key in group)):
                covers.append(list(group))
    return covers


def placement_summary(domain, blockers, template_only=()):
    domain = set(domain)
    effective = {key: set(nodes) & domain for key, nodes in blockers.items()
                 if key not in template_only}
    covers = minimal_covers(domain, effective)
    union = set().union(*effective.values())
    return {"scope": "observed_blocker_sets_not_counterfactual_proof",
            "minimal_observed_covers": covers,
            "uncovered_nodes": sorted(domain - union),
            "template_only_blockers": {key: sorted(set(blockers[key]) & domain)
                                       for key in template_only if blockers.get(key)},
            "joint_cover_only": bool(covers and all(len(group) > 1 for group in covers)),
            "unique_observed_cover": len(covers) == 1,
            "exclusive_witness_nodes": {
                key: sorted(nodes - set().union(*(other for rival, other in effective.items() if rival != key)))
                for key, nodes in sorted(effective.items()) if nodes}}


def selector_matches(labels, selector):
    """Kubernetes labelSelector fragment; reject unsupported/invalid syntax.

    This is a pure template predicate, not a proof of actual Pod admission.
    """
    if not isinstance(labels, dict) or not isinstance(selector, dict):
        raise ValueError("Invalid labels or selector")
    if set(selector) - {"matchLabels", "matchExpressions"}:
        raise ValueError("Unsupported selector field")
    match_labels = selector.get("matchLabels", {})
    expressions = selector.get("matchExpressions", [])
    if not isinstance(match_labels, dict) or not all(
            isinstance(k, str) and k and isinstance(v, str) for k, v in match_labels.items()):
        raise ValueError("Invalid matchLabels")
    if not isinstance(expressions, list):
        raise ValueError("Invalid matchExpressions")
    results = [labels.get(k) == v for k, v in match_labels.items()]
    for expr in expressions:
        if not isinstance(expr, dict) or set(expr) - {"key", "operator", "values"}:
            raise ValueError("Invalid expression")
        key, op, values = expr.get("key"), expr.get("operator"), expr.get("values", [])
        if not isinstance(key, str) or not key or not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise ValueError("Invalid selector expression")
        if op == "In" and values:
            results.append(key in labels and labels[key] in values)
        elif op == "NotIn" and values:
            results.append(key not in labels or labels[key] not in values)
        elif op == "Exists" and not values:
            results.append(key in labels)
        elif op == "DoesNotExist" and not values:
            results.append(key not in labels)
        else:
            raise ValueError("Unsupported selector expression")
    return all(results)


def anti_affinity_witnesses(terms, node_labels, placed_pods, namespace):
    """Positive-only witnesses for same-namespace required anti-affinity.

    Empty/missing pod inventory never establishes absence. Only already
    bound Running Pods with labels and placement are supplied by the caller.
    Namespace selectors, dynamic match keys, and ambiguous topologies fail
    closed rather than being approximated.
    """
    if not isinstance(terms, list) or not terms:
        raise ValueError("Invalid anti-affinity terms")
    blocked = {}
    for term in terms:
        if not isinstance(term, dict) or set(term) - {"labelSelector", "topologyKey", "namespaces"}:
            raise ValueError("Unsupported anti-affinity term")
        topology = term.get("topologyKey")
        namespaces = term.get("namespaces") or [namespace]
        if not isinstance(topology, str) or not topology or namespaces != [namespace]:
            raise ValueError("Unsupported anti-affinity scope")
        selector = term.get("labelSelector")
        # A null selector matches no pods. Do not turn it into an empty
        # selector which matches all pods.
        if selector is None:
            continue
        selector_matches({}, selector)
        if any(not isinstance(labels.get(topology), str) or not labels[topology]
               for labels in node_labels.values()):
            raise ValueError("Incomplete topology labels")
        for pod in placed_pods:
            if pod["node"] not in node_labels or not selector_matches(pod["labels"], selector):
                continue
            value = node_labels[pod["node"]][topology]
            for node, labels in node_labels.items():
                if labels[topology] == value:
                    blocked.setdefault(node, set()).add(pod["ref"])
    return blocked
