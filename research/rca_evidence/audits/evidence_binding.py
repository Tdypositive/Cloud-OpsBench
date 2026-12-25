"""Offline checks of pre-read identity, local facts and question resolution.

A caller supplies trusted pre-read state and the original tool return. Neither
identity nor a factual result can come from the proposed answer alone.
"""
import json
import re
from dataclasses import dataclass
from itertools import combinations

from blind_event_evidence import orders, packet
from blind_node_review import digest, dump
from cdea_node_probe import node_history


@dataclass(frozen=True)
class Request:
    context: str
    scope: tuple
    predicate: str
    tool: str
    arguments: str

    @classmethod
    def bind(cls, before, scope, predicate, tool, arguments):
        if (not isinstance(before, dict) or not before.get("observations")
                or not isinstance(scope, (list, tuple)) or not scope
                or not all(isinstance(x, str) and x.strip() for x in (*scope, predicate, tool))
                or not isinstance(arguments, dict) or not arguments):
            raise ValueError("Incomplete pre-read identity")
        return cls(digest(dump(before)), tuple(scope), predicate, tool, dump(arguments))

    def resolve(self, actual, local):
        """Separate local truth from relevance. Only a matching check can resolve."""
        if (not isinstance(actual, Request) or self.context != actual.context
                or self.scope != actual.scope or self.predicate != actual.predicate):
            return "unbound", "unknown"
        if self.tool != actual.tool or self.arguments != actual.arguments:
            return "other_request", "unknown"
        return "matched", local if local in ("supports", "challenges") else "unknown"


def node_args(arguments):
    if (not isinstance(arguments, dict) or set(arguments) != {"resource_type", "name"}
            or arguments["resource_type"] not in ("node", "nodes")
            or not isinstance(arguments["name"], str) or not arguments["name"].strip()):
        raise ValueError("Ambiguous node request")
    return dict(arguments, resource_type="nodes")


def node_request(before, scope, tool, arguments):
    if tool != "DescribeResource":
        raise ValueError("Not a node description")
    return Request.bind(before, scope, "local_transition_to_unschedulable",
                        tool, node_args(arguments))


@dataclass(frozen=True)
class Source:
    request: Request
    event: str
    state: str

    @classmethod
    def capture(cls, before, scope, tool, args, step, raw):
        """Bind the complete Events section using its original character offsets."""
        request = node_request(before, scope, tool, args)
        if not isinstance(raw, str) or type(step) is not int:
            raise ValueError("Invalid receipt")
        state = node_history(raw, args["name"])["status"]
        if state not in ("toward_enabled", "toward_disabled", "no_pair"):
            raise ValueError("Insufficiently bound history")
        start, = [m.start() for m in re.finditer(r"(?m)^Events:", raw)]
        spans = []
        for line in raw[start:].splitlines(keepends=True):
            spans.append(dict(id=f"E{step}.{start}", text=line))
            start += len(line)
        event = dict(step=step, status="observed", tool=tool, arguments=args, spans=spans)
        return cls(request, dump(event), state)


def evaluate(expected, source, body, claim):
    """Validate against visible rows only. Hidden lines cannot supply missing order."""
    result = dict(local="unbound", relation="unbound", answer="unknown",
                  trigger="unknown", symptom_link="unknown")
    try:
        packet(body)
        before = dict(body, observations=body["observations"][:-1])
        event = body["observations"][-1]
        full = json.loads(source.event)
        actual = node_request(before, source.request.scope, event["tool"], event["arguments"])
        if actual != source.request:
            return result
        visible = {s["id"] for s in event["spans"]}
        filtered = [s for s in full["spans"] if s["id"] in visible]
        if dump(dict(full, spans=filtered)) != dump(event):
            return result
        claims = orders(event)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return result
    local = "unknown" if claim is None else "unsupported"
    if claim in claims:
        if len(claim["lines"]) == 1:
            local = "single"
        elif source.state == claim["state"]:
            local = "supports" if claim["state"] == "toward_disabled" else "challenges"
    result["local"] = local
    result["relation"], result["answer"] = expected.resolve(actual, local)
    return result


def exhaustive(before, reconstruct):
    """Enumerate receipt subsets without a monotonicity assumption.

    reconstruct returns (set of candidate tuples, identity of proposed check).
    The identity here omits the prefix digest because the subset is deliberate.
    """
    rows = before["observations"]
    if len(rows) > 10 or len({r["step"] for r in rows}) != len(rows):
        raise ValueError("Unbounded or duplicate receipt set")
    groups, focus = reconstruct(before)
    same, bound, spurious = [], [], 0
    for size in range(len(rows) + 1):
        for subset in combinations(rows, size):
            covers, target = reconstruct(dict(before, observations=list(subset)))
            if not subset and covers:
                raise ValueError("Evidence-free claim")
            if covers - groups:
                spurious += 1
            if covers & groups:
                same.append(subset)
                if focus is not None and target == focus:
                    bound.append(subset)

    def stats(valid):
        if not valid:
            return dict(valid=0, minimum=None, minima=0, tools=[])
        n = len(valid[0])
        minima = [s for s in valid if len(s) == n]
        tools = sorted({"+".join(sorted(r["tool"] for r in s)) for s in minima})
        return dict(valid=len(valid), minimum=n, minima=len(minima), tools=tools)

    return dict(subsets=2**len(rows), subset_only=spurious, joint=stats(same),
                joint_and_target=stats(bound))
