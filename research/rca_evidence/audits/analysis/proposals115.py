"""CDEA 03.5.3: read-only proposals on a frozen prefix. No executor or labels."""
from collections import Counter
from dataclasses import dataclass
import re

from cdea_actions import select_check
from observation_helpers import RESOURCE_NAME, resource_type, response_status

# Knowledge adapters. A schema alone cannot justify a relation or prediction.
# Each test describes a local observation, never the incident root cause.
TESTS = {
    "pod_ready": ("Pod Ready is False", "Pod Ready is True"),
    "node_ready": ("Node Ready is False", "Node Ready is True"),
    "owner": ("Controller exposes a parent reference", "Explicitly no parent reference"),
    "replicas": ("Current replicas below desired", "Current replicas meet desired"),
}
DETAIL = "DescribeResource"


@dataclass(frozen=True)
class Proposal:
    origin: str
    action: tuple                     # tool + canonical argument JSON
    basis: int
    source: tuple                     # namespace / kind / observed object
    relation: str
    question: str
    supports: str
    challenges: str
    targets: tuple                    # only explicit (candidate, scope, axis) bindings
    dependencies: tuple               # observed receipt(s) needed for the binding


def single(raw, key):
    values = re.findall(r"^" + re.escape(key) + r":[ \t]*([^\n]*)", raw, re.M)
    return values[0].strip() if len(values) == 1 else ""


def identity(raw, kind, name, ns):
    return (isinstance(raw, str) and single(raw, "Name") == name and
            (kind == "nodes" or single(raw, "Namespace") == ns))


def relations(kind, args, raw, ns):
    """Generate typed local questions only for a witnessed gap or dependency."""
    if args.get("namespace") != ns or not ns or not isinstance(raw, str):
        return
    obj = args.get("name")
    if kind == "GetResources":
        lines = [x.split() for x in raw.splitlines() if x.strip()]
        if not lines or lines[0][:2] != ["NAME", "READY"]:
            return
        res = resource_type(args)
        heading = {"pods": "STATUS", "deployments": "UP-TO-DATE"}.get(res)
        if not heading or lines[0][2:3] != [heading]:
            return
        names = Counter(x[0] for x in lines[1:])
        if obj and (len(lines) != 2 or lines[1][0] != obj):
            return
        for row in lines[1:]:
            if len(row) < 3 or names[row[0]] != 1 or not re.fullmatch(RESOURCE_NAME, row[0]):
                continue
            ready = re.fullmatch(r"(\d+)/(\d+)", row[1])
            if not ready or int(ready[1]) >= int(ready[2]):
                continue
            # Completed jobs need not be Ready.
            if res == "pods" and row[2] in {"Completed", "Succeeded", "Terminating"}:
                continue
            yield (res, row[0]), "inventory", res, row[0], "pod_ready" if res == "pods" else "replicas"
        return
    res = resource_type(args)
    if (kind != DETAIL or res not in {"pods", "replicasets"} or
            not isinstance(obj, str) or not re.fullmatch(RESOURCE_NAME, obj)
            or not identity(raw, res, obj, ns)):
        return
    owner = single(raw, "Controlled By")
    parent, target, question = (("ReplicaSet", "replicasets", "owner") if res == "pods"
                                else ("Deployment", "deployments", "replicas"))
    match = re.fullmatch(parent + "/(" + RESOURCE_NAME + ")", owner)
    if match:
        yield (res, obj), "controller", target, match[1], question
    if res == "pods":
        # Only the assigned node. A pending, unassigned Pod does not name a node.
        node = single(raw, "Node").split("/")[0]
        if node != "none" and re.fullmatch(RESOURCE_NAME, node) and verdict(raw, "pod_ready") == "support":
            yield (res, obj), "assignment", "nodes", node, "node_ready"


def verdict(raw, question):
    if not isinstance(raw, str):
        return "unknown"
    if question == "owner":
        owner = single(raw, "Controlled By")
        if re.fullmatch(r"[A-Za-z]+/" + RESOURCE_NAME, owner):
            return "support"
        return "challenge" if owner == "<none>" else "unknown"
    if question == "replicas":
        pair = re.match(r"(\d+) desired\s*\|\s*(\d+) (?:updated|current|total)\b",
                        single(raw, "Replicas"))
        # Deployment "updated" is not the total. Never compare different counters.
        if pair and "updated" not in pair[0]:
            return "support" if int(pair[2]) < int(pair[1]) else "challenge"
        return "unknown"
    if question not in {"pod_ready", "node_ready"}:
        return "unknown"
    tables = re.findall(r"^Conditions:[ \t]*\n((?:[ \t]+[^\n]*\n?)+)", raw, re.M)
    if len(tables) != 1:
        return "unknown"
    values = re.findall(r"^[ \t]+Ready[ \t]+(\S+)", tables[0], re.M)
    return ({"True": "challenge", "False": "support"}.get(values[0], "unknown")
            if len(values) == 1 else "unknown")


def generate(ledger, registry, canonical, refs, gaps):
    """No tool calls. Only observed positive native refs on the v3 path."""
    ns = ledger.namespace
    prior = {canonical(e["tool"], e["args"], registry, ns) for e in ledger.entries}
    blocked, offers = Counter(), set()
    for entry, step in zip(ledger.entries, ledger.steps, strict=True):
        basis, raw = entry["step"], step.observation
        if (basis not in refs or basis <= 0 or step.step_id != basis or entry["status"] != "observed"
                or step.error or response_status(raw) != "observed"):
            continue
        for src, via, kind, name, question in relations(entry["tool"], entry["args"], raw, ns):
            args = dict(resource_type=kind, name=name)
            if kind != "nodes":
                args["namespace"] = ns
            support, challenge = TESTS[question]
            wire = dict(tool=DETAIL, arguments=args, basis=basis, supports=support, challenges=challenge)
            key = canonical(DETAIL, args, registry, ns)
            if key is None:
                blocked["schema"] += 1
            elif key in prior:
                blocked["attempted"] += 1
            elif not select_check([wire], ledger, registry)[0]:
                blocked["not_admitted"] += 1
            else:
                # A local question may have no existing B/M/L/X mapping.
                # Do not claim closure of a global gap by matching an action alone.
                targets = tuple(sorted((r["candidate"], tuple(r["scope"]), r["axis"])
                    for r in gaps if r["status"] == "actionable"
                    and any(w.get("basis") == basis and
                            canonical(w["tool"], w["arguments"], registry, ns) == key
                            for w in r.get("checks", ()))))
                offers.add(Proposal("G1", key, basis, (ns, *src), via, question,
                                    support, challenge, targets, (basis,)))
    return sorted(offers, key=lambda x: (x.action, x.basis, x.source, x.question)), blocked


def direction(raw, parser, pool):
    """G2 synthetic protocol only. Never edit the native input or invent a name."""
    if not isinstance(raw, str) or "**" in raw or raw.count("Action:") != 1:
        return None
    if not re.fullmatch(r"Thought:[^\n]*\nCDEA_DIRECTION=[a-z_]+\nAction: [A-Za-z]+\nAction Input: [^\n]+", raw):
        return None
    parsed = parser.parse(raw)
    if (parsed.get("type") != "tool" or parsed.get("action_name") in {"SelectSymptom", "Submit"}
            or len(re.findall(r"(?im)^\s*Action\s*:", raw)) != 1
            or len(re.findall(r"(?im)^\s*Action Input\s*:", raw)) != 1):
        return None
    note = parsed.get("thought") or ""
    lines = [s.strip() for s in note.splitlines() if "CDEA_DIRECTION" in s]
    if len(lines) != 1 or raw.count("CDEA_DIRECTION") != 1:
        return None
    field = lines[0].removeprefix("CDEA_DIRECTION=")
    if field not in TESTS or field == lines[0]:
        return None
    matches = {p.action for p in pool if p.question == field}
    return next(iter(matches)) if len(matches) == 1 else None
