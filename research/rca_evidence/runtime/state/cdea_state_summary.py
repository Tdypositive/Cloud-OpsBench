"""Optional read-only projection of v3 evidence. No planner or model calls."""
import json
import re
from hashlib import sha256
from cdea_candidate_sets import usable_refs
from cdea_integrated import matches
from observation_helpers import inventory

MARK = "\n\n## Evidence state update (local, unranked)\n"
LIMIT = 900  # chars, all or nothing; never truncate opposing evidence
AXES = dict(B="object", M="mechanism", L="local_link", X="alternatives_excluded")
QUESTIONS = {
    "coverage": "Do actual replicas meet the desired count? Existing instances alone cannot establish this.",
    "readiness": "Which condition, if any, explains the gap between desired and ready replicas?",
    "rejection": "Does the active controller record a creation rejection and its reason?",
    "shared_binding": "Which workload owns the observed instance? Shared ownership alone cannot distinguish mechanisms.",
    "owner_binding": "Does the observed owner bind the instance to the suspected workload?",
    "anti_owner": "Is the displayed scheduling condition bound to the active workload?",
    "independent_state": "Does an independent observation corroborate the local mechanism in the same scope?",
    "service_impact": "Is the local failure linked to an affected service?",
    "route_service": "Does the captured service match the queried host?",
    "route_inventory": "Are ready backends present for the observed selector?",
    "local_link": "Does the mechanism explain the observed operation?",
}


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def fingerprint(value):
    return sha256(encode(value).encode()).hexdigest()


def visible(ledger, history, prompt, refs, format_step):
    entries = {e["step"]: e for e in ledger.entries}
    steps = {s.step_id: s for s in history}
    if (not refs or not refs <= usable_refs(ledger) or len(entries) != len(ledger.entries)
            or len(steps) != len(history)):
        return False
    for ref in refs:
        e, s = entries[ref], steps.get(ref)
        if (not s or s.action_type != "tool" or ref > history[-1].step_id
                or e["args"].get("namespace", ledger.namespace) != ledger.namespace
                or not matches(e, s.action_name, s.action_input, s.observation, s.error)
                or format_step(s) not in prompt):
            return False
    return True


def binding(ledger, changes):
    """When only identity changed, disclose no untested mechanism names."""
    keys = {h for h, axis, _, new in changes if axis == "B" and new == "supported"}
    if not keys:
        return {}, set()
    bindings = []
    for c, info in ledger.evaluated:
        if c.identity not in keys:
            continue
        values = ledger.state["V"][c.identity]
        obj = c.identity.partition("@")[2]
        proof = info["conditions"]["B"]
        if (info.get("candidate_source") != "observed" or not obj
                or values["B"] != "supported" or any(values[k] != "unknown" for k in "MLX")
                or proof["verdict"] != "supported" or proof["negative"] or proof["source_conflicts"]):
            return None
        bindings.append((obj, tuple(info.get("competition_scope_key") or ()),
                         tuple(sorted(proof["positive"]))))
    if len(bindings) != len(keys) or len(set(bindings)) != 1:
        return None
    obj, _, refs = bindings[0]
    if ledger.entries[-1]["step"] not in refs:
        return None
    return dict(new_object_binding=obj, limit="Identity only. Mechanism and causal link remain unverified."), set(refs)


def findings(ledger, changes):
    """Keep the entire locally tested group, including negative verdicts, or abstain."""
    rows, scopes, refs = {}, set(), set()
    altered = {h for h, axis, old, new in changes}
    for candidate, info in ledger.evaluated:
        key = candidate.identity
        values = ledger.state["V"][key]
        if not any(values[k] != "unknown" for k in "ML"):
            continue  # identity alone would advertise untested mechanisms
        scope = info.get("competition_scope_key")
        if (not scope or info.get("candidate_source") != "observed"
                or values["B"] != "supported" or key in rows):
            return None
        scopes.add(tuple(scope))
        fields = {}
        for axis, label in AXES.items():
            f = info["conditions"][axis]
            verdict = values[axis]
            pos, neg = set(f["positive"]), set(f["negative"])
            if (verdict != f["verdict"] or f["source_conflicts"] or pos and neg
                    or verdict not in ("unknown", "supported", "refuted")
                    or bool(pos) != (verdict == "supported") or bool(neg) != (verdict == "refuted")):
                return None
            refs.update(pos | neg)
            fields[label] = [verdict, sorted(pos | neg)]
        rows[key] = fields
    if not rows:
        return binding(ledger, changes)
    if not altered.intersection(rows):
        return {}, set()
    if len(scopes) != 1 or ledger.entries[-1]["step"] not in refs:
        return None
    return dict(scope=list(next(iter(scopes))), local_tests=rows,
                limit="Local observations can coexist. Incident cause and service impact need separate evidence."), refs


def context(packet, ledger):
    """Only explain a current v3 packet. Never restore a prior tool instruction."""
    if not packet:
        return {}, set()
    refs = set(packet["refs"])
    if "minimal_relaxations" in packet:
        total = packet["nodes"]
        # v3's overlap check already rules out a node passing all displayed filters.
        passing = {k: total - n for k, n in packet["blocked"].items()}
        if not passing or any(v < 0 or v > total for v in passing.values()):
            return {}, set()
        return dict(scope=packet["scope"], instance_step=packet["pod_step"],
                    passing_each_filter_in_isolation=passing,
                    passing_all_displayed_filters=0,
                    open_question="Which current blockers were present before the incident? "
                                  "Overlapping counts cannot establish change order."), refs
    goals = packet.get("goals", [])
    if "check" not in packet or len(goals) != 1 or goals[0] not in QUESTIONS:
        return {}, set()
    goal = goals[0]
    data = dict(open_question=QUESTIONS[goal])
    if goal == "coverage":
        basis = packet["check"]["basis"]
        pods = inventory(ledger.raw(basis))
        if basis not in refs or not pods or not all(
                p["status"] == "Running" and p["ready"] == p["expected"] and not p["restarts"]
                for p in pods.values()):
            return {}, set()
        data["running_ready_rows_in_inventory"] = len(pods)
    basis = packet["check"]["basis"]
    if basis not in refs:
        return {}, set()
    e = next((e for e in ledger.entries if e["step"] == basis), None)
    if e:
        # Only the resource in the exact basis receipt, never a similarly named object.
        for key in ("pod", "deployments", "replicasets"):
            obj = e["facts"].get(key)
            if not obj or obj["name"] != e["args"].get("name"):
                continue
            observation = dict(kind=key, name=obj["name"], step=basis)
            for field in ("status", "owner", "replicas"):
                value = obj.get(field)
                if value and re.fullmatch(r"[a-zA-Z0-9./ _|-]{1,120}", value):
                    observation[field] = value
            data["observed_resource"] = observation
    return data, refs


def project(ledger, history, advice, prompt, format_step):
    """Project only new observed progress. Conflict, uncertainty and failure stay distinct."""
    if not history or history[-1].action_type != "tool":
        return "no_tool", {}, []
    if not ledger.entries or ledger.entries[-1]["step"] != history[-1].step_id:
        return "unbound", {}, []
    e, state = ledger.entries[-1], ledger.state
    if e.get("error") or e["status"] != "observed":
        return "error" if e.get("error") or e["status"] == "error" else "unknown", {}, []
    if (state.get("conflicts") or state.get("conflicting_pods") or advice["reason"] == "conflict"
            or any("conflict" in row.values() for row in state["V"].values())):
        return "conflict", {}, []
    if advice["reason"] == "unresolved_tie" or state["P"]["kind"] == "repeat":
        return "tie_or_repeat", {}, []
    found = findings(ledger, state["P"]["changes"])
    if found is None:
        return "ambiguous_scope_or_proof", {}, []
    data, refs = found
    packet = advice.get("packet")
    gap, basis = context(packet, ledger)
    if data and gap:
        # Keep the question separate from local conclusions. Do not merge two scopes.
        data["current_v3_question"] = gap
    else:
        data.update(gap)
    if not data:
        return "no_update", {}, []
    refs |= basis
    if not visible(ledger, history, prompt, refs, format_step):
        return "unverified_source", {}, []
    if "local_tests" in data:
        kind = "verdict"
    elif "new_object_binding" in data:
        kind = "binding"
    elif "instance_step" in data:
        kind = "comparison"
    else:
        kind = "gap"
    return kind, data, sorted(refs)


def render(kind, data, refs):
    if not data:
        return ""
    text = MARK + encode(dict(update=kind, evidence_steps=refs, **data))
    return text if len(text) <= LIMIT else ""
