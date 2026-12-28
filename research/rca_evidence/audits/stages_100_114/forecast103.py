"""Prospective, read-only. No registry, tool calls, labels, answers or budget."""
from observation_helpers import resource_type, named, inventory
from cdea_candidate_sets import usable_refs
from evidence_questions97 import inventory as table


def shared(ledger, wire):
    """Count distinct observed hypotheses blocked on the same object binding."""
    a = wire["arguments"]
    names = set()
    for candidate, info in ledger.evaluated:
        if (info.get("candidate_source") != "observed" or candidate.conditions.get("B") != "unknown"
                or info.get("next_check_obligations") != ["B"]):
            continue
        for w in info.get("next_checks") or ():
            b = w.get("arguments") or {}
            if (w.get("basis") == wire["basis"] and w.get("tool") == wire["tool"]
                    and resource_type(a) == resource_type(b)
                    and a.get("namespace") == b.get("namespace") and a.get("name") == b.get("name")):
                names.add(candidate.identity)
    return len(names) > 1


def forecast(ledger, advice):
    """Predict a possible next resource type. Never infer its identifier from a name."""
    packet = advice.get("packet") or {}
    wire = packet.get("check") or {}
    if advice.get("reason") != "offer" or not wire:
        return None
    args = wire["arguments"]
    kind, name, ns = resource_type(args), args.get("name"), ledger.namespace
    detail = wire["tool"] == "DescribeResource" and bool(name)
    listing = wire["tool"] == "GetResources" and not name
    out = dict(detail=detail, relation=None, shared=False, next_kind=None)
    state = ledger.state
    basis, refs = wire["basis"], set(packet["refs"])
    entries = {e["step"]:e for e in ledger.entries}
    if (args.get("namespace") != ns or basis not in refs or not refs <= usable_refs(ledger)
            or len(entries) != len(ledger.entries) or not all(0 < j < advice["request"] for j in entries)
            or state.get("conflicts") or state.get("conflicting_pods")
            or any("conflict" in row.values() for row in state.get("V", {}).values())):
        return out
    e = entries[basis]
    src = e["args"]
    if src.get("namespace") != ns:
        return out
    raw = ledger.raw(basis)
    if listing and kind=="deployments" and e["tool"]=="GetResources" and resource_type(src)=="pods":
        # Only propose possible discovery. A healthy sample cannot rule out missing workloads.
        pods = inventory(raw)
        if (pods and len(pods)==len(raw.strip().splitlines())-1
                and not any(src.get(k) for k in ("name","label_selector","field_selector","limit"))
                and all(p["ready"]==p["expected"] and p["status"]=="Running" and not p["restarts"]
                        for p in pods.values())):
            out.update(relation="inventory", next_kind=kind)
    if not detail:
        return out
    if any(x["tool"]=="DescribeResource" and x["args"].get("namespace")==ns and
           resource_type(x["args"])==kind and x["args"].get("name")==name for x in ledger.entries):
        return out
    if e["tool"]=="DescribeResource" and resource_type(src)=="pods" and kind=="replicasets":
        pod = dict(ledger.facts("pod")).get(basis) or {}
        if (pod.get("name")==src.get("name") and named(raw,ns,src.get("name"))
                and pod.get("owner")=="ReplicaSet/"+name):
            out.update(relation="owner", next_kind="deployments", shared=shared(ledger,wire))
    if (kind=="deployments" and e["tool"]=="GetResources" and resource_type(src)==kind
            and not src.get("limit") and not src.get("field_selector")):
        step = dict(action_type="tool", action_name=e["tool"], action_input=src, observation=raw,
                    step_id=basis)
        parsed = table(step,ns,lambda k:resource_type({"resource_type":k}))
        if parsed and parsed[1].get(name)=="unmet":
            out.update(relation="deficit", next_kind="replicasets")
    return out
