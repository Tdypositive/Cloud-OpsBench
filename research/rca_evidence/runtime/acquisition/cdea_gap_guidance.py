"""Optional decision support from the current online ledger. No reads or Submit hook."""
import json
import re

from cdea_actions import select_check, validated_arguments
from cdea_candidate_sets import usable_refs
from cdea_node_probe import opportunity
from cdea_observed_coverage import displayed_agreement, grounded_partition
from cdea_quiet_placement import owner_read
from observation_helpers import action_key, resource_type

POLICY = "scoped_gap_guidance_v1"
MARKER = "\n\n## Open evidence checks\n"
GUIDANCE = ("These are optional checks, not findings. Reuse observed facts. Before reading "
            "another configuration, identify a missing predicate that could change the explanation. "
            "Separate current state from past events and local failure from service impact.")
ALIASES = {"resourcequotas": "resourcequota", "endpoint": "endpoints", "ep": "endpoints"}


def identity(tool, args):
    kind = resource_type(args)
    return action_key(tool, dict(args, resource_type=ALIASES.get(kind, kind)))


def proposals(ledger, registry, valid):
    """Attach an explicit question and prerequisites. Do not rank hypotheses."""
    for candidate, info in ledger.evaluated:
        scope = info.get("competition_scope_key")
        values = candidate.conditions
        if (not scope or info.get("candidate_source") != "observed"
                or values.get("B") != "supported" or values.get("M") != "supported"
                or any(v in ("conflict", "refuted") for v in values.values())):
            continue
        refs = {r for key in "BM" for r in info["conditions"][key]["positive"]}
        if not refs or not refs <= valid:
            continue
        if values.get("X") == "unknown":
            for wire in info.get("graded_competition_next_checks") or []:
                if wire.get("basis") in valid and not displayed_agreement(ledger, candidate, info, wire):
                    yield "independent_state", scope, refs, wire
        if values.get("L") == "unknown" and "L" in (info.get("next_check_obligations") or []):
            for wire in info.get("next_checks") or []:
                yield "local_link", scope, refs, wire

        # Explore service impact only for a bound, desired but unavailable workload.
        # A service name cannot be inferred from the deployment name.
        name = info.get("deployment")
        deployments = [(ref, obj) for ref, obj in ledger.facts("deployments")
                       if obj["name"] == name and ref in valid]
        if len(deployments) != 1:
            continue
        ref, obj = deployments[0]
        if (ref not in refs or not re.fullmatch(
                r"[1-9]\d* desired \| \d+ updated \| \d+ total \| 0 available \| [1-9]\d* unavailable",
                obj.get("replicas") or "")):
            continue
        yield "service_impact", scope, refs, dict(
            tool="GetResources", arguments=dict(namespace=ledger.namespace, resource_type="endpoints"),
            basis=ref, supports="An empty backend set suggests a service impact to investigate. Verify the service-to-workload relation separately.",
            challenges="Populated backends weaken an outage claim. Missing rows and similar names establish no link.")

    # Do not automatically walk an entire owner -> node path. Re-plan after each receipt.
    wire = owner_read(ledger, registry)
    if wire:
        refs = {ref for ref, cluster in ledger.facts("cluster") if cluster}
        # A workload template does not establish effective live constraints.
        wire = dict(wire, supports="Check ownership only if it changes attribution. Compare live Pod constraints with the node inventory already seen.")
        yield "owner_binding", ("placement", wire["basis"]), refs, wire
    else:
        plan = opportunity(ledger, registry)
        if plan:
            yield "independent_state", plan["scope"], set(plan["refs"]), plan["wire"]


def frontier(ledger, registry):
    audit = getattr(ledger, "priority_audit", None)
    if audit:
        audit.begin(ledger, registry)
    if (ledger.state.get("conflicts") or ledger.state.get("conflicting_pods")
            or any("conflict" in c.conditions.values() for c, _ in ledger.evaluated)):
        if audit:
            audit.capture([], [], ledger)
            audit.frame["reason"] = "conflict_gate"
        return [], "conflict"
    valid = usable_refs(ledger)
    attempted = set()
    for e in ledger.entries:
        args = validated_arguments(e["tool"], e["args"], registry, ledger.namespace)
        if args is not None:
            attempted.add(identity(e["tool"], args))
    groups = {}
    for goal, scope, refs, wire in proposals(ledger, registry, valid):
        if not refs or not refs <= valid or wire.get("basis") not in valid:
            if audit:
                audit.reject("invalid_source", wire, refs, goal)
            continue
        admitted, _ = select_check([wire], ledger, registry)
        if not admitted:
            if audit:
                audit.reject("admission_failed", wire, refs, goal)
            continue
        tool, args = admitted["tool"], admitted["arguments"]
        key = identity(tool, validated_arguments(tool, args, registry, ledger.namespace))
        if key in attempted:
            if audit:
                audit.reject("already_read", wire, refs, goal)
            continue
        group = groups.setdefault(key, dict(goals=set(), refs=set(), scopes=set(), checks=[]))
        group["goals"].add(goal)
        group["refs"].update(refs | {wire["basis"]})
        group["scopes"].add(tuple(scope))
        group["checks"].append(admitted)
    rows = []
    scopes = []
    for key, group in groups.items():
        # One wire with ambiguous provenance is not an object binding.
        if len(group["scopes"]) != 1:
            if audit:
                audit.reject("ambiguous_scope", group["checks"][0], group["refs"], sorted(group["goals"]))
            continue
        checks = group["checks"]
        if any(w != checks[0] for w in checks):
            if audit:
                audit.reject("inconsistent_check", group["checks"][0], group["refs"], sorted(group["goals"]))
            continue
        goals = group["goals"]
        priority = [int(g in goals) for g in
                    ("independent_state", "local_link", "service_impact", "owner_binding")]
        rows.append(dict(goals=sorted(goals), refs=sorted(group["refs"]),
                         priority=priority, check=checks[0]))
        if audit:
            scopes.append((key, next(iter(group["scopes"]))))
    if audit:
        audit.capture(rows, scopes, ledger)
    rows.sort(key=lambda r: r["priority"], reverse=True)
    if not rows:
        return [], "no_admissible_check"
    if len(rows) == 1 and rows[0]["goals"] == ["owner_binding"]:
        row = rows[0]
        basis = row["check"]["basis"]
        pod = dict(ledger.facts("pod"))[basis]
        clusters = [c for ref, c in ledger.facts("cluster") if c and ref in row["refs"]]
        if len(clusters) == 1:
            count = grounded_partition(pod, ledger.raw(basis), clusters[0])
            if count:
                return [dict(refs=row["refs"], live_nodes_with_matching_blockers=count,
                             limits="Live placement already covered. Ownership, initiating change and recovery remain unverified.")], "reuse"
    if len(rows) > 1 and rows[0]["priority"] == rows[1]["priority"]:
        return rows, "unresolved_tie"
    return rows, "offer"


def render(packet):
    if not packet:
        return ""
    return MARKER + json.dumps(packet, sort_keys=True, separators=(",", ":")) + "\n" + GUIDANCE


def advance(acquisition, history, *, policy=POLICY, planner=None, repeated=None):
    ledger, records = acquisition.ledger, acquisition.records
    if not history:
        return ""
    last = history[-1]
    previous = records[-1] if records else {}
    packet, rows, reason = None, [], "no_new_receipt"
    if (last.action_type == "tool" and ledger.entries
            and ledger.entries[-1]["step"] == last.step_id and not last.error
            and ledger.entries[-1]["status"] == "observed"):
        rows, reason = (frontier if planner is None else planner)(ledger, acquisition.registry)
        if reason in ("offer", "reuse"):
            best = rows[0]
            packet = dict(best, other_open_goals=sorted({g for r in rows[1:] for g in r["goals"]}))
            last_view = next((r for r in reversed(records) if r["reason"] != "no_new_receipt"), {})
            if last_view.get("frontier") == rows or (repeated is not None and any(
                    r["packet"] and repeated(r["packet"], packet) for r in records)):
                packet, reason = None, "unchanged"
    elif (last.action_type == "internal" and last.action_name == "SelectSymptom"
          and not last.error and previous.get("reason") in ("offer", "reuse")
          and previous["request"] == last.step_id and render(previous["packet"]) in last.prompt):
        packet, rows, reason = previous["packet"], previous["frontier"], "carry"
    records.append(dict(trigger=policy, request=last.step_id + 1, reason=reason,
                        frontier=rows, packet=packet,
                        effect=ledger.actions[-1]["effect"] if last.action_type == "tool" and ledger.actions else None))
    return render(packet)


def verify(trace, ledger, records, *, policy=POLICY):
    """Check delivery, earlier receipt provenance and the one permitted carry."""
    steps = trace["steps"]
    if len(records) != max(0, len(steps)-1) or any(e["step"] <= 0 for e in ledger):
        raise ValueError("Unexpected gap request or automatic read")
    observed = {e["step"] for e in ledger if e["status"] == "observed" and not e.get("error")}
    for i, step in enumerate(steps):
        row = records[i-1] if i else {}
        packet = row.get("packet")
        prompt = step["prompt"]
        if prompt.count(MARKER) != int(bool(packet)) or render(packet) not in prompt:
            raise ValueError("Gap notice missing or altered")
        if not i:
            continue
        prior = steps[i-1]
        if (row["trigger"] != policy or row["request"] != step["step_id"]
                or row["reason"] not in {"offer", "reuse", "carry", "unchanged", "no_new_receipt",
                                         "no_admissible_check", "unresolved_tie", "conflict"}
                or bool(packet) != (row["reason"] in ("offer", "reuse", "carry"))):
            raise ValueError("Gap advice identity mismatch")
        if packet:
            refs = set(packet["refs"])
            if (not refs or not row["frontier"] or not refs <= observed or ("check" in packet and packet["check"]["basis"] not in refs) or max(refs) >= step["step_id"]
                    or any(packet[k] != v for k,v in row["frontier"][0].items())):
                raise ValueError("Unbound gap advice")
            if row["reason"] == "carry":
                if (i < 2 or records[i-2]["reason"] not in ("offer", "reuse") or records[i-2]["packet"] != packet
                        or prior["action_type"] != "internal" or prior["action_name"] != "SelectSymptom"
                        or prior.get("error")):
                    raise ValueError("Stale gap carry")
            elif prior["step_id"] not in observed or prior["action_type"] != "tool":
                raise ValueError("Gap advice without a new observation")
