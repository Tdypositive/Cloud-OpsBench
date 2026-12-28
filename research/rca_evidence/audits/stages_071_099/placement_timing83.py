"""Offline cross-receipt audit. No assumption that two displayed ages share a clock."""
import re

from asrs_scheduling import CORDON
from cdea_node_probe import age_bounds, node_history
from observation_helpers import named, resource_type


def failure_age(raw):
    """One displayed last occurrence only. Never convert a repeat span into event onset."""
    if not isinstance(raw, str):
        return None
    lines = [line for line in raw.splitlines() if re.match(r"^\s*Warning\s+FailedScheduling\b", line)]
    if len(lines) != 1:
        return None
    m = re.fullmatch(r"\s*Warning\s+FailedScheduling\s+(\S+)"
                     r"(?:\s+\(x[1-9]\d* over (?:\d+[dhms])+\))?"
                     r"\s+default-scheduler\s+0/[1-9]\d* nodes are available: .+", lines[0])
    return age_bounds(m[1]) if m else None


def order(bounds, skew=None):
    if bounds is None or skew is None:
        return "unknown"
    if type(skew) is not int or skew < 0 or bounds[0] > bounds[1]:
        raise ValueError("Invalid skew bound or interval")
    if bounds[0] > skew:
        return "before"
    if bounds[1] < -skew:
        return "after"
    return "overlap"


def anchor(ledger, view):
    """Reconstruct, without scoring, a single observed app -> Pod -> constraint location."""
    if not view or view.get("kind") != "comparison":
        return None
    from candidate_context82 import project
    if view != project(ledger):
        return None
    targets = {x["target"] for x in view["candidates"]}
    if len(targets) != 1 or not next(iter(targets)).startswith("app/"):
        return None
    target = next(iter(targets))
    candidates = [info for c, info in ledger.evaluated
                  if c.identity == CORDON+"@"+target and info.get("candidate_source") == "observed"
                  and info.get("validator") == "snapshot_scheduling"]
    if len(candidates) != 1:
        return None
    info, = candidates
    nodes = info.get("displayed_removal_witnesses", {}).get(CORDON) or []
    domain = info["captured_placement_predicates"]
    if len(nodes) != 1 or nodes[0] not in domain["blocked"][CORDON]:
        return None
    refs = set(domain["refs"])
    pods = [(i,p) for i,p in ledger.facts("pod") if i in refs and p["name"] == info["pod"]]
    owners = [r for i,r in ledger.facts("replicasets") if i in refs and r["name"] == info["replicaset"]]
    inventories = [c for i,c in ledger.facts("cluster") if i in refs and c]
    if (len(pods) != 1 or len(owners) != 1 or len(inventories) != 1
            or pods[0][1]["owner"] != "ReplicaSet/"+owners[0]["name"]
            or owners[0]["owner"] != "Deployment/"+target[4:]
            or not named(ledger.raw(pods[0][0]), ledger.namespace, info["pod"])
            or set(domain["nodes"]) != {n["name"] for n in inventories[0]["nodes"]}):
        return None
    return dict(target=target, node=nodes[0], others=sorted(set(domain["nodes"])-set(nodes)),
                failure=failure_age(ledger.raw(pods[0][0])), refs=sorted(refs))


def assess(bound, tool, args, raw):
    """Only a node-local fact can be resolved. The historical causal link stays open."""
    def result(status, direction=None, bounds=None):
        return dict(status=status, local_direction=direction, lead_range_if_aligned=bounds,
                    order_at_unknown_skew=order(bounds), incident_link="unknown")
    if (not bound or tool != "DescribeResource" or resource_type(args) not in ("nodes","node")
            or args.get("name") != bound["node"]):
        return result("out_of_scope")
    event = node_history(raw, bound["node"])
    direction = event["status"]
    if direction == "toward_enabled":
        # The prefix already binds this node as blocked by the captured cordon predicate.
        # A consistent enabled description is a disagreement with that premise.
        return result("inventory_disagreement", direction)
    if direction != "toward_disabled":
        return result(direction)
    if not bound["failure"]:
        return result("no_unique_failure_time", direction)
    disabled = event["rows"]["NodeNotSchedulable"]
    failure = bound["failure"]
    return result("conditional_order", direction,
                  [disabled[0]-failure[1], disabled[1]-failure[0]])


def last_loss(domain, before, changes):
    """Toy set dynamics only. Identify which addition closed the final displayed option."""
    if not domain or not before or any(not s <= domain for s in before.values()):
        return None
    state = {k:set(v) for k,v in before.items()}
    if set().union(*state.values()) == domain:
        return None
    result = None
    for key, nodes in changes:
        if key not in state or not nodes or not nodes <= domain or state[key] & nodes:
            return None
        state[key].update(nodes)
        if result is None and set().union(*state.values()) == domain:
            result = key
    return result


def alternate_histories(domain, blocked, pair, node):
    """Same final displayed sets and same focal node change. Move the rival change only.

    These are logical alternatives, not claims about observed controller operations.
    Keep all shared/other predicates and all other blocked nodes fixed.
    """
    domain = set(domain)
    final = {k:set(v) for k,v in blocked.items()}
    if (len(set(pair)) != 2 or CORDON not in pair or not set(pair) <= final.keys()
            or not domain or set().union(*final.values()) != domain):
        return None
    rival, = set(pair) - {CORDON}

    def exclusive(key):
        return final[key] - set().union(*(v for k,v in final.items() if k != key))

    if exclusive(CORDON) != {node} or not exclusive(rival):
        return None
    initial = {k:set(v) for k,v in final.items()}
    initial[CORDON].remove(node)
    # Move the entire exclusive subset together. Do not choose a node by its name.
    other = exclusive(rival)
    initial[rival] -= other
    steps = [(CORDON,{node}), (rival,other)]
    last = [last_loss(domain, initial, sequence) for sequence in (steps, steps[::-1])]
    if set(last) != set(pair):
        return None
    return dict(initial_clear=len(domain-set().union(*initial.values())),
                if_rival_earlier=last[1], if_rival_later=last[0])
